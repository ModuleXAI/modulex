import { db } from '../lib/database.js';
import jsonpatch from 'fast-json-patch';
import { logger } from '../utils/logger.js';

export type Operation = jsonpatch.Operation;

export interface EdgeIdentity {
  source: string;
  target: string;
  sourceHandle?: string;
  targetHandle?: string;
}

export type IdAddressedOperation =
  | { op: 'add_node'; nodeId: string; node: unknown }
  | { op: 'update_node'; nodeId: string; patch: Operation }
  | { op: 'remove_node'; nodeId: string }
  | { op: 'add_edge'; edge: unknown }
  | { op: 'remove_edge'; edge: EdgeIdentity }
  | { op: 'remove_node_edges'; nodeId: string };

export type WorkflowOperation = Operation | IdAddressedOperation;

const ID_OPERATION_NAMES = new Set<IdAddressedOperation['op']>([
  'add_node',
  'update_node',
  'remove_node',
  'add_edge',
  'remove_edge',
  'remove_node_edges',
]);

export function isIdAddressedOperation(
  operation: WorkflowOperation
): operation is IdAddressedOperation {
  return ID_OPERATION_NAMES.has(operation.op as IdAddressedOperation['op']);
}

/**
 * Sanitize patches to remove undefined values before applying.
 * - Skips add/replace/test patches where value is undefined
 * - Strips undefined properties from object values
 */
function sanitizePatches(patches: Operation[]): Operation[] {
  const result: Operation[] = [];
  for (const patch of patches) {
    if (patch.op === 'add' || patch.op === 'replace' || patch.op === 'test') {
      if ((patch as { value?: unknown }).value === undefined) {
        logger.warn({ path: patch.path, op: patch.op }, 'Skipping patch - value is undefined');
        continue;
      }
      if (typeof (patch as { value?: unknown }).value === 'object' && (patch as { value?: unknown }).value !== null) {
        try {
          const sanitized = JSON.parse(JSON.stringify((patch as { value?: unknown }).value));
          result.push({ ...patch, value: sanitized } as Operation);
          continue;
        } catch {
          logger.warn({ path: patch.path, op: patch.op }, 'Skipping patch - value is not serializable');
          continue;
        }
      }
    }
    result.push(patch);
  }
  return result;
}

function workflowDocument(schema: Record<string, unknown>): {
  document: Record<string, unknown>;
  pathPrefix: '' | '/workflow';
} {
  if (schema.workflow && typeof schema.workflow === 'object' && schema.workflow !== null) {
    return {
      document: schema.workflow as Record<string, unknown>,
      pathPrefix: '/workflow',
    };
  }
  return { document: schema, pathPrefix: '' };
}

function edgeMatchesIdentity(edge: unknown, identity: EdgeIdentity): boolean {
  if (!edge || typeof edge !== 'object') return false;
  const candidate = edge as Record<string, unknown>;
  if (candidate.source !== identity.source || candidate.target !== identity.target) return false;
  if (
    identity.sourceHandle !== undefined &&
    candidate.sourceHandle !== identity.sourceHandle
  ) return false;
  if (
    identity.targetHandle !== undefined &&
    candidate.targetHandle !== identity.targetHandle
  ) return false;
  return true;
}

function prefixNodePatch(
  patch: Operation,
  nodePath: string
): Operation {
  const relativePath = patch.path.startsWith('/') ? patch.path : `/${patch.path}`;
  const prefixed = { ...patch, path: `${nodePath}${relativePath}` } as Operation;
  if ('from' in patch && typeof patch.from === 'string') {
    const relativeFrom = patch.from.startsWith('/') ? patch.from : `/${patch.from}`;
    return { ...prefixed, from: `${nodePath}${relativeFrom}` } as Operation;
  }
  return prefixed;
}

function translatePlainPatch(
  patch: Operation,
  pathPrefix: '' | '/workflow'
): Operation {
  if (pathPrefix === '/workflow') return patch;

  const translated = patch.path.startsWith('/workflow/')
    ? { ...patch, path: patch.path.replace('/workflow/', '/') }
    : { ...patch };

  if ('from' in translated && typeof translated.from === 'string') {
    return {
      ...translated,
      from: translated.from.startsWith('/workflow/')
        ? translated.from.replace('/workflow/', '/')
        : translated.from,
    } as Operation;
  }
  return translated as Operation;
}

/**
 * Resolve one operation against the document as it exists immediately before
 * that operation is applied. This is called only after applyPatches has locked
 * and read the workflow row, so emitted array indices cannot become stale.
 */
function translateWorkflowOperation(
  schema: Record<string, unknown>,
  operation: WorkflowOperation
): Operation[] {
  const { document, pathPrefix } = workflowDocument(schema);
  if (!isIdAddressedOperation(operation)) {
    return [translatePlainPatch(operation, pathPrefix)];
  }

  const nodes = Array.isArray(document.nodes) ? document.nodes : [];
  const edges = Array.isArray(document.edges) ? document.edges : [];
  const nodesPath = `${pathPrefix}/nodes`;
  const edgesPath = `${pathPrefix}/edges`;

  switch (operation.op) {
    case 'add_node':
      return [{ op: 'add', path: `${nodesPath}/-`, value: operation.node }];

    case 'update_node': {
      const nodeIndex = nodes.findIndex((node) =>
        !!node && typeof node === 'object' &&
        (node as Record<string, unknown>).id === operation.nodeId
      );
      if (nodeIndex === -1) return [];
      return [prefixNodePatch(operation.patch, `${nodesPath}/${nodeIndex}`)];
    }

    case 'remove_node': {
      const nodeIndex = nodes.findIndex((node) =>
        !!node && typeof node === 'object' &&
        (node as Record<string, unknown>).id === operation.nodeId
      );
      return nodeIndex === -1
        ? []
        : [{ op: 'remove', path: `${nodesPath}/${nodeIndex}` }];
    }

    case 'add_edge':
      return [{ op: 'add', path: `${edgesPath}/-`, value: operation.edge }];

    case 'remove_edge': {
      const edgeIndex = edges.findIndex((edge) => edgeMatchesIdentity(edge, operation.edge));
      return edgeIndex === -1
        ? []
        : [{ op: 'remove', path: `${edgesPath}/${edgeIndex}` }];
    }

    case 'remove_node_edges':
      return edges
        .map((edge, index) => ({ edge, index }))
        .filter(({ edge }) => {
          if (!edge || typeof edge !== 'object') return false;
          const candidate = edge as Record<string, unknown>;
          return candidate.source === operation.nodeId || candidate.target === operation.nodeId;
        })
        .sort((a, b) => b.index - a.index)
        .map(({ index }) => ({ op: 'remove' as const, path: `${edgesPath}/${index}` }));
  }
}

/**
 * Normalize workflow schema to flat structure.
 * Converts nested { workflow: { nodes, edges, ... } } to flat { nodes, edges, ... }
 *
 * Exported for unit testing — see tests/normalizeSchemaToFlat.test.ts, which
 * pins the regression that this allowlist preserves `start_position`.
 */
export function normalizeSchemaToFlat(schema: Record<string, unknown>): Record<string, unknown> {
  // Check if schema has nested 'workflow' object with nodes/edges
  if (
    schema.workflow &&
    typeof schema.workflow === 'object' &&
    schema.workflow !== null
  ) {
    const nested = schema.workflow as Record<string, unknown>;
    if ('nodes' in nested || 'edges' in nested) {
      // Extract from nested structure to flat
      const flat: Record<string, unknown> = {
        metadata: nested.metadata || schema.metadata || {},
        config: nested.config || schema.config || {},
        state_schema: nested.state_schema || schema.state_schema || {},
        nodes: nested.nodes || [],
        edges: nested.edges || [],
        entry_point: nested.entry_point || '__start__',
      };

      // Preserve optional fields
      if (nested.input_parameters) flat.input_parameters = nested.input_parameters;
      if (nested.end_points) flat.end_points = nested.end_points;
      // START-node canvas position. Flat/top-level, optional (absent on old
      // workflows). MUST be preserved here — this allowlist rebuild is the only
      // thing standing between a correctly-applied `add /workflow/start_position`
      // patch and Postgres, so omitting it silently drops the position on every
      // room eviction/reload even though the live session looks correct.
      if (nested.start_position) flat.start_position = nested.start_position;

      logger.info({ hadNestedWorkflow: true }, 'Normalized nested workflow schema to flat structure');
      return flat;
    }
  }

  // Already flat or doesn't have workflow wrapper
  return schema;
}

export interface Workflow {
  id: string;
  organizationId: string;
  creatorId: string | null;
  name: string;
  description: string | null;
  version: string;
  status: string;
  visibility: string;
  workflowSchema: Record<string, unknown>;
  input: Record<string, unknown>;   // Separate input column
  config: Record<string, unknown>;  // Separate config column
  editVersion: number;
  lastEditedBy: string | null;
  lastEditedAt: Date | null;
  liveDeploymentId: string | null;  // Current live deployment ID
  createdAt: Date;
  updatedAt: Date;
}

export async function getWorkflow(workflowId: string): Promise<Workflow | null> {
  const rows = await db.query<{
    id: string;
    organization_id: string;
    creator_id: string | null;
    name: string;
    description: string | null;
    version: string;
    status: string;
    visibility: string;
    workflow_schema: Record<string, unknown>;
    input: Record<string, unknown>;
    config: Record<string, unknown>;
    edit_version: number;
    last_edited_by: string | null;
    last_edited_at: Date | null;
    live_deployment_id: string | null;
    created_at: Date;
    updated_at: Date;
  }>(`
    SELECT * FROM workflows WHERE id = $1
  `, [workflowId]);

  if (rows.length === 0) return null;

  const row = rows[0];
  return {
    id: row.id,
    organizationId: row.organization_id,
    creatorId: row.creator_id,
    name: row.name,
    description: row.description,
    version: row.version,
    status: row.status,
    visibility: row.visibility,
    workflowSchema: row.workflow_schema,
    input: row.input || {},
    config: row.config || {},
    editVersion: row.edit_version || 0,
    lastEditedBy: row.last_edited_by,
    lastEditedAt: row.last_edited_at,
    liveDeploymentId: row.live_deployment_id,
    createdAt: row.created_at,
    updatedAt: row.updated_at,
  };
}

export async function getWorkflowEditVersion(workflowId: string): Promise<number> {
  const rows = await db.query<{ edit_version: number }>(`
    SELECT COALESCE(edit_version, 0) as edit_version FROM workflows WHERE id = $1
  `, [workflowId]);

  return rows[0]?.edit_version || 0;
}

/**
 * ⚠️ READ THIS BEFORE EMITTING A PATCH ANYWHERE IN THIS SERVICE.
 *
 * **A patch addressing a location that does not exist takes down the entire
 * batch.** Not just itself — every patch queued alongside it, including
 * unrelated edits from other operations. This is the single recurring failure
 * mode of this service, and it has bitten several separate times:
 *
 *   1. `start_position` — `replace /workflow/start_position/x` on the first
 *      drag, before the key existed (see handlers/movePatches.ts).
 *   2. The `conditional` -> `if_else`/`llm_router`/`loop` split — a stale client
 *      emitting `conditional_config` paths at a migrated node (see
 *      WorkflowRoom.dropMismatchedRoutingPatches).
 *   3. Optional routing keys — `replace` on `default_target` / `body_end` /
 *      `exit_target` / a `routes` key the first time it is set.
 *
 * It is structural, not incidental. Two appliers disagree by design:
 *
 * - `WorkflowRoom.applyPatchToObject` (in-memory, broadcast to peers) is
 *   permissive: it auto-creates missing intermediate objects for add/replace and
 *   silently skips what it cannot navigate. The edit appears to succeed and the
 *   client is ACKed.
 * - `jsonpatch.applyPatch(currentSchema, validPatches, true, false)` below runs
 *   with `validate = true` and throws `OPERATION_PATH_UNRESOLVABLE` instead.
 *
 * So the room and the database diverge, invisibly, and the users keep editing a
 * canvas that is no longer being saved.
 *
 * Rules that follow from this:
 *
 * - Use `add`, not `replace`, for any OBJECT MEMBER that is not guaranteed to
 *   exist in stored JSON — every `Optional[...]` field and every field with a
 *   server-side default qualifies. `add` is create-or-overwrite and produces an
 *   identical document when the key does exist, so there is no downside.
 *   (`add` on an ARRAY INDEX inserts and shifts — never make that swap blindly.)
 *   Judge "guaranteed" against the BACKEND's NodeDefinition, not against this
 *   service's NodeSchema: our interface marks `name`, `description`, `enabled`
 *   and `config` required, but the backend has the first two as
 *   `Optional[str] = None`, `enabled` defaulted, and does not declare `config`
 *   at all. Only `x` and `y` are required there, which is why they are the sole
 *   remaining `replace` on a node field (see handlers/movePatches.ts) — there it
 *   is a real invariant check rather than an assumption.
 * - Neither op creates missing PARENTS. When the parent may be absent, emit the
 *   whole parent object with one `add`, or do not emit the patch at all.
 *   See `buildMovePatches` and `stateFieldDescriptionPatches` for both shapes.
 * - Server-generated node and edge operations identify their targets by id.
 *   Any JSON-Patch array index is derived below, after the row lock, against
 *   the document produced by every earlier operation in the batch.
 *
 * `WorkflowRoom.flushPatches` drops an `invalid_patch` batch rather than
 * re-queueing it, so one bad patch costs that batch instead of every subsequent
 * save in the room. That bounds the damage; it does not make it free. Grep the
 * logs for `Dropping unsaveable patch batch`.
 */
export async function applyPatches(
  workflowId: string,
  userId: string,
  patches: WorkflowOperation[],
  expectedVersion: number
): Promise<{ success: boolean; newVersion: number; error?: string }> {
  return db.transaction(async (client) => {
    // 1. Lock and get current workflow
    const { rows } = await client.query(`
      SELECT workflow_schema, COALESCE(edit_version, 0) as edit_version
      FROM workflows
      WHERE id = $1
      FOR UPDATE
    `, [workflowId]);

    if (rows.length === 0) {
      return { success: false, newVersion: 0, error: 'workflow_not_found' };
    }

    const currentVersion = rows[0].edit_version;
    const currentSchema = rows[0].workflow_schema;

    // 2. Version conflict check
    if (expectedVersion < currentVersion) {
      return {
        success: false,
        newVersion: currentVersion,
        error: 'version_conflict',
      };
    }

    // 3. Translate id-addressed operations only after the row lock is held.
    // Resolve and apply one operation at a time so later operations see the
    // document produced by earlier ones while preserving batch causality.
    let newSchema: Record<string, unknown>;
    let workingSchema = structuredClone(currentSchema) as Record<string, unknown>;
    const resolvedPatches: Operation[] = [];
    try {
      for (const operation of patches) {
        const translated = sanitizePatches(
          translateWorkflowOperation(workingSchema, operation)
        );
        for (const patch of translated) {
          if (
            patch.op === 'remove' &&
            jsonpatch.getValueByPointer(workingSchema, patch.path) === undefined
          ) {
            logger.warn({ path: patch.path }, 'Skipping remove patch - path does not exist');
            continue;
          }
          const result = jsonpatch.applyPatch(workingSchema, [patch], true, false);
          workingSchema = result.newDocument as Record<string, unknown>;
          resolvedPatches.push(patch);
        }
      }
      // Normalize to flat structure after applying patches
      newSchema = normalizeSchemaToFlat(workingSchema);
    } catch (err) {
      const error = err as Error;
      logger.error({
        errorMessage: error.message,
        operationCount: patches.length,
        resolvedPatchCount: resolvedPatches.length,
        hasWorkflowKey: 'workflow' in currentSchema,
      }, 'Failed to apply patches');
      resolvedPatches.forEach((p, i) => {
        logger.error({ index: i, patch: p }, 'Patch detail');
      });
      return { success: false, newVersion: currentVersion, error: 'invalid_patch' };
    }

    const newVersion = currentVersion + 1;

    // 5. Update workflow
    await client.query(`
      UPDATE workflows
      SET
        workflow_schema = $1,
        edit_version = $2,
        last_edited_by = $3,
        last_edited_at = NOW(),
        updated_at = NOW()
      WHERE id = $4
    `, [JSON.stringify(newSchema), newVersion, userId, workflowId]);

    // 6. Save to history (optional, for undo/redo)
    await client.query(`
      INSERT INTO workflow_edit_history (id, workflow_id, edit_version, user_id, patches, created_at)
      VALUES ($1, $2, $3, $4, $5, $6)
      ON CONFLICT (workflow_id, edit_version) DO NOTHING
    `, [crypto.randomUUID(), workflowId, newVersion, userId, JSON.stringify(patches), new Date()]);

    logger.info({ workflowId, newVersion, patchCount: patches.length }, 'Patches applied');

    return { success: true, newVersion };
  });
}

export async function createWorkflow(
  organizationId: string,
  creatorId: string,
  name: string,
  schema: Record<string, unknown>
): Promise<Workflow> {
  const id = crypto.randomUUID();
  const now = new Date();

  // Normalize schema to flat structure before saving
  const normalizedSchema = normalizeSchemaToFlat(schema);

  const rows = await db.query<{ id: string }>(`
    INSERT INTO workflows (
      id,
      organization_id,
      creator_id,
      name,
      workflow_schema,
      edit_version,
      version,
      status,
      visibility,
      tags,
      input,
      config,
      created_at,
      updated_at
    )
    VALUES ($1, $2, $3, $4, $5, 0, '1.0.0', 'active', 'organization', '[]'::jsonb, '{}'::jsonb, '{"thread_id": null}'::jsonb, $6, $7)
    RETURNING id
  `, [id, organizationId, creatorId, name, JSON.stringify(normalizedSchema), now, now]);

  const workflow = await getWorkflow(rows[0].id);
  return workflow!;
}

export async function deleteWorkflow(workflowId: string): Promise<boolean> {
  const result = await db.query(`
    DELETE FROM workflows WHERE id = $1 RETURNING id
  `, [workflowId]);

  return result.length > 0;
}

// Update input column separately (not part of workflow_schema)
export async function updateInput(
  workflowId: string,
  userId: string,
  input: Record<string, unknown>,
  expectedVersion: number
): Promise<{ success: boolean; newVersion: number; error?: string }> {
  return db.transaction(async (client) => {
    // 1. Lock and get current version
    const { rows } = await client.query(`
      SELECT COALESCE(edit_version, 0) as edit_version
      FROM workflows
      WHERE id = $1
      FOR UPDATE
    `, [workflowId]);

    if (rows.length === 0) {
      return { success: false, newVersion: 0, error: 'workflow_not_found' };
    }

    const currentVersion = rows[0].edit_version;

    // 2. Version conflict check
    if (expectedVersion < currentVersion) {
      return {
        success: false,
        newVersion: currentVersion,
        error: 'version_conflict',
      };
    }

    const newVersion = currentVersion + 1;

    // 3. Update input column
    await client.query(`
      UPDATE workflows
      SET
        input = $1,
        edit_version = $2,
        last_edited_by = $3,
        last_edited_at = NOW(),
        updated_at = NOW()
      WHERE id = $4
    `, [JSON.stringify(input), newVersion, userId, workflowId]);

    logger.info({ workflowId, newVersion }, 'Input updated');

    return { success: true, newVersion };
  });
}

export interface WorkflowListItem {
  id: string;
  name: string;
  description: string | null;
  category: string | null;
  status: string;
  visibility: string;
  tags: string[];
  version: string;
  creator_id: string | null;
  input: Record<string, unknown>;
  live_deployment_id: string | null;
  created_at: string;
  updated_at: string;
}

export async function getWorkflowsList(organizationId: string): Promise<{
  workflows: WorkflowListItem[];
  total: number;
}> {
  const rows = await db.query<{
    id: string;
    name: string;
    description: string | null;
    category: string | null;
    status: string;
    visibility: string;
    tags: string[];
    version: string;
    creator_id: string | null;
    input: Record<string, unknown>;
    live_deployment_id: string | null;
    created_at: Date;
    updated_at: Date;
  }>(`
    SELECT
      id,
      COALESCE(
        workflow_schema->'metadata'->>'name',
        workflow_schema->'workflow'->'metadata'->>'name',
        name
      ) as name,
      description, category, status, visibility,
      tags, version, creator_id, input, live_deployment_id,
      created_at, updated_at
    FROM workflows
    WHERE organization_id = $1
    ORDER BY created_at DESC
  `, [organizationId]);

  const workflows: WorkflowListItem[] = rows.map(row => ({
    id: row.id,
    name: row.name,
    description: row.description,
    category: row.category,
    status: row.status,
    visibility: row.visibility,
    tags: row.tags || [],
    version: row.version,
    creator_id: row.creator_id,
    input: row.input || {},
    live_deployment_id: row.live_deployment_id,
    created_at: row.created_at.toISOString(),
    updated_at: row.updated_at.toISOString(),
  }));

  return {
    workflows,
    total: workflows.length,
  };
}
