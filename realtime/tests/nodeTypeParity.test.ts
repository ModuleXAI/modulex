/** Verify the realtime canvas contract against the Python node registry. */
import { existsSync, readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

import { CONFIG_KEYS_FOR_TEST } from '../src/utils/nodeNormalizer.js';

const BACKEND_SCHEMAS = '../py/app/models/workflow_schemas.py';

function backendConfigFields(): Map<string, string> | null {
  if (!existsSync(BACKEND_SCHEMAS)) return null;

  const source = readFileSync(BACKEND_SCHEMAS, 'utf8');
  const block = source.match(/NODE_TYPE_TO_CONFIG_FIELD = \{([\s\S]*?)\n\}/);
  if (!block) return null;

  const pairs = new Map<string, string>();
  for (const [, type, field] of block[1].matchAll(/'([a-z_]+)':\s*'([a-z_]+)'/g)) {
    pairs.set(type, field);
  }
  return pairs.size ? pairs : null;
}

describe('node type parity with the backend', () => {
  const backend = backendConfigFields();
  if (!backend) throw new Error("Missing Python node registry");

  it('knows every node type the backend accepts', () => {
    const missing = [...backend!.keys()].filter((type) => !(type in CONFIG_KEYS_FOR_TEST));
    expect(missing, `types the backend has and this service does not: ${missing.join(', ')}`)
      .toEqual([]);
  });

  it('agrees with the backend about where each config lives', () => {
    const disagreements = [...backend!.entries()]
      .filter(([type, field]) => type in CONFIG_KEYS_FOR_TEST && CONFIG_KEYS_FOR_TEST[type] !== field)
      .map(([type, field]) => `${type}: backend=${field} ws=${CONFIG_KEYS_FOR_TEST[type]}`);

    expect(disagreements).toEqual([]);
  });

  it('claims no node type the backend does not have', () => {
    // The reverse direction, which is how a renamed type leaves a ghost: this service keeps
    // normalising into a key nothing reads.
    const extra = Object.keys(CONFIG_KEYS_FOR_TEST).filter((type) => !backend!.has(type));
    expect(extra).toEqual([]);
  });

  it('routes a sub-workflow node to sub_workflow_config, not workflow_config', () => {
    // The single entry that does not follow the `{type}_config` pattern, and the one a future
    // edit is most likely to "fix" into inconsistency.
    expect(CONFIG_KEYS_FOR_TEST.workflow).toBe('sub_workflow_config');
  });
});
