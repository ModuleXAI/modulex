// Modified for the self-hosted version of ModuleX.
'use client'


import { publicApi } from '@/lib/backend'
import { useState, useEffect, useCallback, useMemo, memo, useRef, type RefObject } from 'react'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import { nodeCategoryClass, nodeCategoryHex, type NodeCategory } from '@/lib/node-colors'
import { statusBorderClass, statusDotClass, statusTextClass } from '@/lib/status-styles'
import { useCopyToClipboard } from '@/lib/hooks/use-copy-to-clipboard'
import {
  workflowsAPI,
  type Deployment,
  type DeploymentDetail,
  type WorkflowSchema,
  type TriggerRegistrations,
} from '@/lib/api/workflows'
import { nodeHandles } from '@/lib/workflow/node-capabilities'
import {
  ReactFlow,
  Background,
  ReactFlowProvider,
  useReactFlow,
  Handle,
  Position,
  type NodeProps as FlowNodeProps,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import {
  Rocket,
  RotateCcw,
  Trash2,
  Check,
  Copy,
  Loader2,
  Terminal,
  Braces,
  FileCode,
  CheckCircle2,
  Clock,
  Zap,
  Code2,
  GitBranch,
  Eye,
  Maximize2,
  Plus,
} from 'lucide-react'
import { toast } from 'sonner'
import { toPng } from 'html-to-image'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { ScheduleTab, type ScheduleTabRef, type ScheduleView } from '@/components/schedules/schedule-tab'
import { useOrganizationRole } from '@/hooks/use-organization-role'
import { useAppOrganization } from '@/hooks/use-app-organization'
import { invalidateMcpPublishingAfterDeploymentChange } from '@/hooks/use-mcp-publishing-query'
import { track } from '@/lib/analytics'
import { useQueryClient } from '@tanstack/react-query'

interface WorkflowDeploymentDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  workflowId: string
  workflowName: string
  workflowSchema?: WorkflowSchema
  liveDeploymentId: string | null | undefined
  onDeploySuccess?: (deployment: Deployment) => void
  // Tab to land on when opened (publish popover's API row deep-links here).
  initialTab?: 'deploy' | 'schedule' | 'api'
}

type Tab = 'deploy' | 'schedule' | 'api'
type SDKLanguage = 'curl' | 'python' | 'javascript'

// Node type chrome rides the family palette (lib/node-colors.ts --nt-* vars),
// matching the main canvas language: family-tinted border + soft family
// header on the standard node surface.
const familyPreviewStyle = (category: NodeCategory): { container: string; header: string } => ({
  container: cn('bg-(--node-bg)', nodeCategoryClass[category].border),
  header: nodeCategoryClass[category].bg,
})

const NODE_TYPE_STYLES: Record<string, { container: string; header: string }> = {
  llm: familyPreviewStyle('llm'),
  agent: familyPreviewStyle('agent'),
  tool: familyPreviewStyle('tool'),
  function: familyPreviewStyle('function'),
  transformer: familyPreviewStyle('transformer'),
  if_else: familyPreviewStyle('if_else'),
  llm_router: familyPreviewStyle('llm_router'),
  loop: familyPreviewStyle('loop'),
  parallel: familyPreviewStyle('parallel'),
  conditional: familyPreviewStyle('conditional'),
  interrupt: familyPreviewStyle('interrupt'),
  guardrails: familyPreviewStyle('guardrails'),
  knowledge: familyPreviewStyle('knowledge'),
  files: familyPreviewStyle('files'),
  workflow: familyPreviewStyle('workflow'),
  memory: familyPreviewStyle('memory'),
  evaluator: familyPreviewStyle('evaluator'),
  wait: familyPreviewStyle('wait'),
  response: familyPreviewStyle('response'),
  manual_trigger: familyPreviewStyle('manual_trigger'),
  schedule_trigger: familyPreviewStyle('schedule_trigger'),
  webhook_trigger: familyPreviewStyle('webhook_trigger'),
  api_trigger: familyPreviewStyle('api_trigger'),
  default: {
    container: 'border-fill-2 bg-card',
    header: 'bg-fill-2',
  },
  unknown: {
    container: 'border-fill-2 bg-card',
    header: 'bg-fill-2',
  },
}

// Mini preview node component - matches main canvas design
const PreviewNode = memo(({ data }: FlowNodeProps) => {
  const nodeType = data.nodeType as string || 'default'
  const styles = NODE_TYPE_STYLES[nodeType] || NODE_TYPE_STYLES.default
  const label = data.label as string || data.name as string || 'Node'
  const handles = nodeHandles(nodeType)

  return (
    <div
      className={cn(
        'rounded-md border shadow-xs overflow-hidden',
        'min-w-[100px] max-w-[120px]',
        styles.container
      )}
    >
      {/* Target Handle */}
      {handles.target && <Handle type="target" position={Position.Left} className="w-2! h-2! bg-muted-foreground/30! border-muted-foreground/50!" />}

      {/* Header */}
      <div className={cn('px-2 py-1.5 border-b border-fill-3', styles.header)}>
        <div className="text-xs font-semibold truncate text-foreground">
          {label}
        </div>
      </div>

      {/* Footer */}
      <div className="px-2 py-1 bg-(--bg-surface)/50">
        <div className="text-xs text-muted-foreground truncate capitalize">
          {nodeType}
        </div>
      </div>

      {/* Source Handle */}
      {handles.source && <Handle type="source" position={Position.Right} className="w-2! h-2! bg-muted-foreground/30! border-muted-foreground/50!" />}
    </div>
  )
})
PreviewNode.displayName = 'PreviewNode'

// Start node for preview — trigger family, matching the canvas START card
const PreviewStartNode = memo(() => (
  <div className="rounded-full w-8 h-8 bg-(--nt-trigger-bg) border-2 border-(--nt-trigger-fg)/50 flex items-center justify-center">
    <div className="w-2 h-2 rounded-full bg-(--nt-trigger-disc)" />
    <Handle
      type="source"
      position={Position.Right}
      className="w-2! h-2! bg-(--nt-trigger-bg)! border-(--nt-trigger-fg)!"
    />
  </div>
))
PreviewStartNode.displayName = 'PreviewStartNode'

// Known node types for preview canvas
const KNOWN_NODE_TYPES = new Set([
  'llm', 'agent', 'tool', 'function', 'transformer',
  'if_else', 'llm_router', 'loop', 'parallel', 'conditional',
  'interrupt', 'guardrails', 'knowledge', 'files', 'workflow', 'memory',
  'evaluator', 'wait', 'response', 'manual_trigger', 'schedule_trigger',
  'webhook_trigger', 'api_trigger', 'note'
])

// Node types for preview canvas
const previewNodeTypes: Record<string, typeof PreviewNode | typeof PreviewStartNode> = {
  llm: PreviewNode,
  agent: PreviewNode,
  tool: PreviewNode,
  function: PreviewNode,
  transformer: PreviewNode,
  if_else: PreviewNode,
  llm_router: PreviewNode,
  loop: PreviewNode,
  parallel: PreviewNode,
  conditional: PreviewNode,
  interrupt: PreviewNode,
  guardrails: PreviewNode,
  knowledge: PreviewNode,
  files: PreviewNode,
  workflow: PreviewNode,
  memory: PreviewNode,
  evaluator: PreviewNode,
  wait: PreviewNode,
  response: PreviewNode,
  manual_trigger: PreviewNode,
  schedule_trigger: PreviewNode,
  webhook_trigger: PreviewNode,
  api_trigger: PreviewNode,
  note: PreviewNode,
  start: PreviewStartNode,
  // Fallback type for unknown nodes
  unknown: PreviewNode,
}

function formatRelativeTime(dateString: string): string {
  const date = new Date(dateString)
  const now = new Date()
  const diffMs = now.getTime() - date.getTime()
  const diffMins = Math.floor(diffMs / 60000)
  const diffHours = Math.floor(diffMins / 60)
  const diffDays = Math.floor(diffHours / 24)

  if (diffMins < 1) return 'just now'
  if (diffMins < 60) return `${diffMins}m ago`
  if (diffHours < 24) return `${diffHours}h ago`
  if (diffDays < 7) return `${diffDays}d ago`
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(date)
}

// Convert workflow schema to ReactFlow format
function schemaToFlow(schema: WorkflowSchema | undefined) {
  if (!schema || !schema.nodes || !schema.edges) return { nodes: [], edges: [] }

  // Find the minimum x position to calculate start node position.
  // -200 keeps the fallback derive in lockstep with the canvas (START_X_OFFSET)
  // and the BE composer's _START_X_OFFSET, so a legacy workflow with no stored
  // start_position previews START in the same column the canvas places it.
  const minX = schema.nodes.length > 0
    ? Math.min(...schema.nodes.map(n => n.x)) - 200
    : 0
  const avgY = schema.nodes.length > 0
    ? schema.nodes.reduce((sum, n) => sum + n.y, 0) / schema.nodes.length
    : 150

  // Add start node — use the persisted START position when present, else derive.
  const startNode = {
    id: '__start__',
    type: 'start',
    position: schema.start_position ?? { x: minX, y: avgY },
    data: {},
  }

  const nodes = [
    startNode,
    ...schema.nodes.map((node) => {
      // Use 'unknown' type for nodes not in our known types
      const nodeType = KNOWN_NODE_TYPES.has(node.type) ? node.type : 'unknown'
      return {
        id: node.id,
        type: nodeType,
        position: { x: node.x, y: node.y },
        data: {
          label: node.name || node.id,
          name: node.name,
          nodeType: node.type, // Keep original type for display
          description: node.description,
        },
      }
    }),
  ]

  const flowEdges: Array<{
    id: string
    source: string
    target: string
    type: string
    style: { stroke: string; strokeWidth: number; strokeDasharray?: string }
    animated?: boolean
  }> = []

  // Edge style - using direct color for SVG compatibility
  const edgeStyle = { stroke: nodeCategoryHex.unknown, strokeWidth: 2 }

  // Add edge from start to entry point
  if (schema.entry_point && schema.entry_point !== '__start__') {
    flowEdges.push({
      id: 'e-start-entry',
      source: '__start__',
      target: schema.entry_point,
      type: 'smoothstep',
      style: edgeStyle,
    })
  }

  // Process all edges
  schema.edges.forEach((edge, index) => {
    // Normal edge with direct target
    if (edge.target) {
      flowEdges.push({
        id: `e-${edge.source}-${edge.target}-${index}`,
        source: edge.source,
        target: edge.target,
        type: 'smoothstep',
        style: edgeStyle,
      })
    }

  })

  return { nodes, edges: flowEdges }
}

// Capture the React Flow canvas as a PNG data URL
async function captureFlowAsImage(element: HTMLElement): Promise<string> {
  // Find the .react-flow element inside the container
  const flowElement = element.querySelector('.react-flow') as HTMLElement
  if (!flowElement) throw new Error('React Flow element not found')

  // Resolve the app background at capture time so the PNG matches the active
  // theme (toPng needs a concrete color; fall back to the legacy literal).
  const appBg = getComputedStyle(document.documentElement)
    .getPropertyValue('--bg-app')
    .trim()

  const dataUrl = await toPng(flowElement, {
    backgroundColor: appBg || '#09090b',
    quality: 0.95,
    pixelRatio: 2,
    filter: (node) => {
      // Exclude interactive controls from the capture
      if (node instanceof HTMLElement) {
        const className = node.className || ''
        if (typeof className === 'string' && (
          className.includes('react-flow__controls') ||
          className.includes('react-flow__minimap')
        )) {
          return false
        }
      }
      return true
    },
  })

  return dataUrl
}

// Convert data URL to Blob
function FitViewControl() {
  const { fitView } = useReactFlow()

  return (
    <button
      type="button"
      aria-label="Fit to view"
      onClick={() => fitView({ duration: 200, padding: 0.2 })}
      className="absolute top-2 right-2 z-10 w-7 h-7 rounded-md bg-(--bg-overlay) border border-fill-2 shadow-xs flex items-center justify-center text-muted-foreground hover:text-foreground focus-visible:text-foreground transition-colors"
      title="Fit to view"
    >
      <Maximize2 size={14} strokeWidth={1.5} aria-hidden="true" />
    </button>
  )
}

// Mini Canvas Preview Component
function MiniCanvasPreview({
  schema,
  label,
  isLive,
  isLoading,
  containerRef,
}: {
  schema: WorkflowSchema | undefined
  label: string
  isLive?: boolean
  isLoading?: boolean
  containerRef?: RefObject<HTMLDivElement>
}) {
  // All hooks must be called before any conditional returns
  const { nodes, edges } = useMemo(
    () => schemaToFlow(schema),
    [schema]
  )

  const fitViewOptions = useMemo(() => ({
    padding: 0.2,
    duration: 0,
  }), [])

  const defaultEdgeOptions = useMemo(() => ({
    type: 'smoothstep',
    style: { stroke: nodeCategoryHex.unknown, strokeWidth: 2 },
  }), [])

  const schemaKey = schema ? `${schema.metadata?.name}-${schema.nodes?.length ?? 0}-${schema.edges?.length ?? 0}` : 'empty'

  if (isLoading) {
    return (
      <div className="h-full flex items-center justify-center bg-fill-3">
        <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin text-muted-foreground" />
      </div>
    )
  }

  if (!schema) {
    return (
      <div className="h-full flex flex-col items-center justify-center bg-fill-3 text-muted-foreground">
        <GitBranch className="h-6 w-6 mb-2 opacity-40" />
        <span className="text-xs">Select a version to preview</span>
      </div>
    )
  }

  if (nodes.length <= 1) {
    return (
      <div className="h-full flex flex-col items-center justify-center bg-fill-3 text-muted-foreground">
        <GitBranch className="h-6 w-6 mb-2 opacity-40" />
        <span className="text-xs">Empty workflow</span>
        <span className="text-xs text-muted-foreground mt-1">Add nodes to see preview</span>
      </div>
    )
  }

  return (
    <div className="h-full relative" ref={containerRef}>
      <ReactFlow
        key={schemaKey}
        nodes={nodes}
        edges={edges}
        nodeTypes={previewNodeTypes}
        defaultEdgeOptions={defaultEdgeOptions}
        fitView
        fitViewOptions={fitViewOptions}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable={false}
        panOnDrag={true}
        panOnScroll={true}
        zoomOnScroll={true}
        zoomOnPinch={true}
        zoomOnDoubleClick={false}
        minZoom={0.1}
        maxZoom={1.5}
        proOptions={{ hideAttribution: true }}
        className="bg-transparent cursor-grab active:cursor-grabbing"
      >
        <Background gap={20} size={1} color="hsl(var(--border) / 0.4)" />
        <FitViewControl />
      </ReactFlow>

      {/* Label overlay */}
      <div className="absolute bottom-2 left-2 right-2 flex items-center justify-between pointer-events-none">
        <div className="flex items-center gap-1.5 px-2 py-1 rounded-md bg-(--bg-overlay) border border-fill-2 shadow-xs">
          <Eye size={14} strokeWidth={1.5} className="text-muted-foreground" />
          <span className="text-xs text-muted-foreground truncate max-w-[120px] sm:max-w-[180px]">{label}</span>
        </div>
        {isLive && (
          <Badge variant="success" className={cn("gap-1 px-2 py-1 rounded-md text-xs shadow-xs", statusBorderClass.success)}>
            <div aria-hidden="true" className={cn('w-1.5 h-1.5 rounded-full motion-safe:animate-pulse', statusDotClass.success)} />
            Live
          </Badge>
        )}
      </div>
    </div>
  )
}

export function WorkflowDeploymentDialog({
  open,
  onOpenChange,
  workflowId,
  workflowName,
  workflowSchema,
  liveDeploymentId,
  onDeploySuccess,
  initialTab = 'deploy',
}: WorkflowDeploymentDialogProps) {
  const { copyToClipboard, isCopied } = useCopyToClipboard({ timeout: 2000 })
  const { canEdit } = useOrganizationRole()
  const { organizationId } = useAppOrganization()
  const queryClient = useQueryClient()

  const [activeTab, setActiveTab] = useState<Tab>(initialTab)

  // Land on the requested tab each open (API row in the publish popover).
  useEffect(() => {
    if (open) setActiveTab(initialTab)
  }, [open, initialTab])
  const [deployments, setDeployments] = useState<Deployment[]>([])
  const [loadingDeployments, setLoadingDeployments] = useState(false)
  const [deploying, setDeploying] = useState(false)
  const [triggerRegistrations, setTriggerRegistrations] = useState<TriggerRegistrations | null>(null)
  const [selectedSDK, setSelectedSDK] = useState<SDKLanguage>('curl')
  const [activating, setActivating] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<string | null>(null)
  const [deleteConfirmId, setDeleteConfirmId] = useState<string | null>(null)

  // Preview state
  const [selectedDeploymentId, setSelectedDeploymentId] = useState<string | null>(null)
  const [previewSchema, setPreviewSchema] = useState<WorkflowSchema | undefined>(undefined)
  const [loadingPreview, setLoadingPreview] = useState(false)

  // Schedule tab state
  const [scheduleView, setScheduleView] = useState<ScheduleView>('list')
  const [scheduleSubmitting, setScheduleSubmitting] = useState(false)
  const scheduleTabRef = useRef<ScheduleTabRef>(null)

  // Hidden capture canvas ref - always renders current workflow for screenshot
  const captureContainerRef = useRef<HTMLDivElement>(null)

  const fetchDeployments = useCallback(async () => {
    if (!workflowId) return
    setLoadingDeployments(true)
    try {
      const response = await workflowsAPI.listDeployments(workflowId, { limit: 20 })
      setDeployments(response.deployments)

      // Auto-select live deployment or first one
      const live = response.deployments.find(d => d.is_live)
      if (live) {
        setSelectedDeploymentId(live.id)
      } else if (response.deployments.length > 0) {
        setSelectedDeploymentId(response.deployments[0].id)
      }
    } catch {
      toast.error('Failed to load deployments')
    } finally {
      setLoadingDeployments(false)
    }
  }, [workflowId])

  // Fetch deployment detail for preview
  const fetchDeploymentPreview = useCallback(async (deploymentId: string) => {
    if (!workflowId) return
    setLoadingPreview(true)
    try {
      const detail = await workflowsAPI.getDeployment(workflowId, deploymentId)
      // Use deployment schema if it has nodes, otherwise fall back to current workflow
      const deploymentSchema = detail.workflow_schema
      if (deploymentSchema?.nodes && deploymentSchema.nodes.length > 0) {
        setPreviewSchema(deploymentSchema)
      } else {
        // Deployment has no nodes (old deployment), show current workflow instead
        setPreviewSchema(workflowSchema)
      }
    } catch {
      // On error, fall back to current workflow
      setPreviewSchema(workflowSchema)
    } finally {
      setLoadingPreview(false)
    }
  }, [workflowId, workflowSchema])

  useEffect(() => {
    if (open && workflowId) {
      fetchDeployments()
      setActiveTab('deploy')
      setSelectedDeploymentId(null)
      setPreviewSchema(undefined)
      setTriggerRegistrations(null)
    }
  }, [open, workflowId, fetchDeployments])

  // Fetch preview when selection changes
  useEffect(() => {
    if (selectedDeploymentId) {
      // Reset preview and show loading while fetching deployment schema
      setPreviewSchema(undefined)
      setLoadingPreview(true)
      fetchDeploymentPreview(selectedDeploymentId)
    } else if (deployments.length === 0) {
      // No deployments yet - show current workflow
      setPreviewSchema(workflowSchema)
      setLoadingPreview(false)
    } else {
      // Deployments exist but none selected - show nothing until selection
      setPreviewSchema(undefined)
      setLoadingPreview(false)
    }
  }, [selectedDeploymentId, fetchDeploymentPreview, workflowSchema, deployments.length])

  const handleDeploy = async () => {
    if (!workflowId) return
    setDeploying(true)
    try {
      let schemaImageUrl: string | undefined

      // Capture the workflow schema as an image
      try {
        schemaImageUrl = await captureSchemaImage()
      } catch (captureError) {
        // Don't block deployment if image capture fails
        console.warn('Failed to capture schema image:', captureError)
      }

      const deployment = await workflowsAPI.deployWorkflow(workflowId, {
        schema_image_url: schemaImageUrl,
      })
      setTriggerRegistrations(deployment.trigger_registrations ?? null)
      track('workflow_deployed', { workflow_id: workflowId, deployment_id: deployment.id })
      toast.success('Workflow published')
      await Promise.all([
        fetchDeployments(),
        organizationId
          ? invalidateMcpPublishingAfterDeploymentChange(
              queryClient,
              organizationId
            )
          : Promise.resolve(),
      ])
      setSelectedDeploymentId(deployment.id)
      onDeploySuccess?.(deployment)
    } catch (error: any) {
      toast.error('Failed to publish', { description: error?.message })
    } finally {
      setDeploying(false)
    }
  }

  const handleActivate = async (deploymentId: string) => {
    if (!workflowId) return
    setActivating(deploymentId)
    try {
      await workflowsAPI.activateDeployment(workflowId, deploymentId)
      toast.success('Activated')
      await Promise.all([
        fetchDeployments(),
        organizationId
          ? invalidateMcpPublishingAfterDeploymentChange(
              queryClient,
              organizationId
            )
          : Promise.resolve(),
      ])
    } catch (error: any) {
      toast.error('Failed to activate', { description: error?.message })
    } finally {
      setActivating(null)
    }
  }

  const handleDelete = async (deploymentId: string) => {
    if (!workflowId) return
    setDeleting(deploymentId)
    setDeleteConfirmId(null)
    try {
      await workflowsAPI.deleteDeployment(workflowId, deploymentId)
      track('workflow_deployment_deleted', { workflow_id: workflowId, deployment_id: deploymentId })
      toast.success('Deleted')
      await Promise.all([
        fetchDeployments(),
        organizationId
          ? invalidateMcpPublishingAfterDeploymentChange(
              queryClient,
              organizationId
            )
          : Promise.resolve(),
      ])
      if (selectedDeploymentId === deploymentId) {
        setSelectedDeploymentId(null)
      }
    } catch (error: any) {
      toast.error('Failed to delete', { description: error?.message })
    } finally {
      setDeleting(null)
    }
  }

  // Store the PNG with this deployment on the local database.
  const captureSchemaImage = useCallback(async (): Promise<string | undefined> => {
    if (!captureContainerRef.current) return undefined
    return captureFlowAsImage(captureContainerRef.current)
  }, [])

  const apiBaseUrl = publicApi()

  const codeExamples = useMemo(() => ({
    curl: `curl -X POST "${apiBaseUrl}/v1/workflows/${workflowId}/execute" \\
  -H "Authorization: Bearer \$MODULEX_API_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{
    "input": { "message": "Hello" }
  }'`,
    python: `from modulex import Modulex

client = Modulex(
    api_key="mx_live_YOUR_API_KEY",
    organization_id="your-org-id",
)

run = await client.executions.run(
    workflow_id="${workflowId}",
    input={"message": "Hello"},
    stream=True,
)

async for event in client.executions.listen(run_id=run["run_id"]):
    if event.event == "done":
        print(f"Finished in {event.data['total_execution_time_ms']}ms")
        break`,
    javascript: `import { Modulex } from 'modulex-js';

const client = new Modulex({
  apiKey: process.env.MODULEX_API_KEY,
  organizationId: 'your-org-id',
});

const run = await client.executions.run({
  workflowId: '${workflowId}',
  input: { message: 'Hello' },
  stream: true,
});

for await (const event of client.executions.listen(run.run_id)) {
  if (event.type === 'done') {
    console.log(\`Finished in \${event.data.total_execution_time_ms}ms\`);
    break;
  }
}`,
  }), [workflowId, apiBaseUrl])

  const handleCopyCode = () => {
    copyToClipboard(codeExamples[selectedSDK])
    track('workflow_api_copied', { workflow_id: workflowId, sdk: selectedSDK })
    toast.success('Copied')
  }

  const isFirstDeploy = !liveDeploymentId
  const selectedDeployment = deployments.find(d => d.id === selectedDeploymentId)
  // Check if there's a live deployment from fetched deployments (more reliable than prop)
  const hasLiveDeployment = deployments.some(d => d.is_live) || !!liveDeploymentId
  const previewLabel = selectedDeployment
    ? `v${selectedDeployment.version}${selectedDeployment.deployment_note ? ` - ${selectedDeployment.deployment_note}` : ''}`
    : deployments.length === 0
      ? 'Current (unsaved)'
      : 'Select a version'
  const triggerLabel = (nodeId: string) =>
    workflowSchema?.nodes.find((node) => node.id === nodeId)?.name || nodeId
  const triggerRegistrationDetails = triggerRegistrations ? [
    triggerRegistrations.created.length > 0 && `Schedules created: ${triggerRegistrations.created.map(triggerLabel).join(', ')}`,
    triggerRegistrations.updated.length > 0 && `Schedules updated: ${triggerRegistrations.updated.map(triggerLabel).join(', ')}`,
    triggerRegistrations.deactivated.length > 0 && `Schedules deactivated: ${triggerRegistrations.deactivated.map(triggerLabel).join(', ')}`,
    triggerRegistrations.webhooks_created.length > 0 && `Webhooks issued: ${triggerRegistrations.webhooks_created.map(triggerLabel).join(', ')}`,
  ].filter((item): item is string => Boolean(item)) : []

  return (
    <>
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent className="w-[calc(100vw-2rem)] max-w-[600px] lg:max-w-[800px] h-[calc(100dvh-4rem)] sm:h-[540px] sm:max-h-[calc(100dvh-4rem)] overflow-hidden p-0 flex flex-col">
          <div className="flex flex-col lg:flex-row flex-1 min-h-0">
            {/* Left Panel - Info */}
            <div className="hidden lg:flex lg:w-[200px] shrink-0 flex-col bg-fill-3 border-r border-fill-2">
              <div className="p-5 flex-1 flex flex-col">
                <DialogHeader className="space-y-3">
                  <div className="w-10 h-10 rounded-xl bg-primary/10 flex items-center justify-center">
                    <Rocket className="w-5 h-5 text-primary" />
                  </div>
                  <div>
                    <DialogTitle className="text-base font-semibold">
                      Publish
                    </DialogTitle>
                    <DialogDescription className="text-xs text-muted-foreground/80 mt-1">
                      Publish your workflow
                    </DialogDescription>
                  </div>
                </DialogHeader>

                <div className="mt-6 space-y-3 flex-1">
                  <div className="flex items-center gap-3">
                    <div className="w-7 h-7 rounded-lg bg-fill-3 border border-fill-3 flex items-center justify-center shrink-0">
                      <Zap size={14} strokeWidth={1.5} className="text-muted-foreground" />
                    </div>
                    <div>
                      <p className="text-xs font-medium">Instant</p>
                      <p className="text-xs text-muted-foreground">Publish in seconds</p>
                    </div>
                  </div>

                  <div className="flex items-center gap-3">
                    <div className="w-7 h-7 rounded-lg bg-fill-3 border border-fill-3 flex items-center justify-center shrink-0">
                      <RotateCcw size={14} strokeWidth={1.5} className="text-muted-foreground" />
                    </div>
                    <div>
                      <p className="text-xs font-medium">Rollback</p>
                      <p className="text-xs text-muted-foreground">Switch versions</p>
                    </div>
                  </div>

                  <div className="flex items-center gap-3">
                    <div className="w-7 h-7 rounded-lg bg-fill-3 border border-fill-3 flex items-center justify-center shrink-0">
                      <Code2 size={14} strokeWidth={1.5} className="text-muted-foreground" />
                    </div>
                    <div>
                      <p className="text-xs font-medium">API Access</p>
                      <p className="text-xs text-muted-foreground">REST endpoints</p>
                    </div>
                  </div>
                </div>
              </div>

              {/* Info footer - aligned with footer */}
              <div className="border-t border-fill-2 px-4 py-2.5 shrink-0">
                <p className="text-xs text-muted-foreground leading-relaxed">
                  Each publish creates an immutable version snapshot.
                </p>
              </div>
            </div>

            {/* Right Panel - Content */}
            <div className="flex-1 min-w-0 flex flex-col min-h-0 overflow-hidden">
              {/* Compact Header - shown when left panel is hidden */}
              <div className="lg:hidden p-4 pb-3 border-b border-fill-3 shrink-0 bg-(--bg-surface)">
                <DialogHeader>
                  <div className="flex items-center gap-2">
                    <div className="w-8 h-8 rounded-lg bg-primary/10 flex items-center justify-center">
                      <Rocket className="w-4 h-4 text-primary" />
                    </div>
                    <div>
                      <DialogTitle className="text-sm font-semibold">Publish</DialogTitle>
                      <DialogDescription className="text-xs text-muted-foreground/80">
                        {workflowName}
                      </DialogDescription>
                    </div>
                  </div>
                </DialogHeader>
              </div>

              {/* Tabs */}
              <div role="tablist" className="flex border-b border-fill-2 shrink-0">
                {[
                  { id: 'deploy' as Tab, label: 'Publish' },
                  { id: 'schedule' as Tab, label: 'Schedule' },
                  { id: 'api' as Tab, label: 'API' },
                ].map((tab) => (
                  <button
                    key={tab.id}
                    role="tab"
                    id={`deployment-tab-${tab.id}`}
                    aria-selected={activeTab === tab.id}
                    aria-controls={`deployment-tabpanel-${tab.id}`}
                    onClick={() => setActiveTab(tab.id)}
                    className={cn(
                      'flex-1 py-3 text-xs font-medium transition-colors relative focus-visible:bg-fill-2',
                      activeTab === tab.id
                        ? 'text-foreground'
                        : 'text-muted-foreground hover:text-foreground/80 focus-visible:text-foreground/80'
                    )}
                  >
                    {tab.label}
                    {activeTab === tab.id && (
                      <div className="absolute bottom-0 left-0 right-0 h-[2px] bg-primary" />
                    )}
                  </button>
                ))}
              </div>

              {/* Deploy Tab */}
              {activeTab === 'deploy' && (
                <div
                  role="tabpanel"
                  id="deployment-tabpanel-deploy"
                  aria-labelledby="deployment-tab-deploy"
                  className="flex-1 flex flex-col min-h-0 overflow-hidden"
                >
                  {triggerRegistrations && (
                    <div className="border-b border-(--status-info-br) bg-(--status-info-0) px-3 py-2.5 text-xs text-(--status-info-1) sm:px-4">
                      <p className="font-medium">Trigger registrations updated</p>
                      {triggerRegistrationDetails.length > 0 ? (
                        <ul className="mt-1 space-y-0.5 leading-relaxed">
                          {triggerRegistrationDetails.map((item) => <li key={item}>{item}</li>)}
                        </ul>
                      ) : <p className="mt-1 leading-relaxed">No runtime trigger registrations changed.</p>}
                    </div>
                  )}
                  {/* Canvas Preview - show image if deployment has one, otherwise interactive preview */}
                  {deployments.length > 0 && (
                    <div className="h-[120px] sm:h-[160px] border-b border-fill-2 shrink-0">
                      {selectedDeployment?.schema_image_url ? (
                        <div className="h-full relative bg-fill-3">
                          <img
                            src={selectedDeployment.schema_image_url}
                            alt={`Workflow schema v${selectedDeployment.version}`}
                            className="w-full h-full object-contain"
                          />
                          {/* Label overlay */}
                          <div className="absolute bottom-2 left-2 right-2 flex items-center justify-between pointer-events-none">
                            <div className="flex items-center gap-1.5 px-2 py-1 rounded-md bg-(--bg-overlay) border border-fill-2 shadow-xs">
                              <Eye size={14} strokeWidth={1.5} className="text-muted-foreground" />
                              <span className="text-xs text-muted-foreground truncate max-w-[120px] sm:max-w-[180px]">{previewLabel}</span>
                            </div>
                            {selectedDeployment?.is_live && (
                              <Badge variant="success" className={cn("gap-1 px-2 py-1 rounded-md text-xs shadow-xs", statusBorderClass.success)}>
                                <div aria-hidden="true" className={cn('w-1.5 h-1.5 rounded-full motion-safe:animate-pulse', statusDotClass.success)} />
                                Live
                              </Badge>
                            )}
                          </div>
                        </div>
                      ) : (
                        <ReactFlowProvider>
                          <MiniCanvasPreview
                            schema={previewSchema}
                            label={previewLabel}
                            isLive={selectedDeployment?.is_live}
                            isLoading={loadingPreview}
                          />
                        </ReactFlowProvider>
                      )}
                    </div>
                  )}

                  {/* Version List */}
                  <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
                    <div className="px-3 sm:px-4 py-2 border-b border-fill-3 flex items-center justify-between shrink-0">
                      <span className="text-2xs font-medium text-muted-foreground uppercase tracking-wider">
                        Versions
                      </span>
                      <span className="text-xs text-muted-foreground">
                        {deployments.length} total
                      </span>
                    </div>

                    <div
                      className="flex-1 min-h-0 overflow-y-auto max-h-[200px] sm:max-h-none"
                      style={{ scrollbarWidth: 'thin', scrollbarColor: 'var(--border) transparent' }}
                    >
                      {loadingDeployments ? (
                        <div className="flex items-center justify-center py-10">
                          <Loader2 size={16} strokeWidth={1.5} className="motion-safe:animate-spin text-muted-foreground" />
                        </div>
                      ) : deployments.length === 0 ? (
                        <div className="flex flex-col items-center justify-center py-10 text-muted-foreground">
                          <GitBranch className="h-6 w-6 mb-2 opacity-30" />
                          <span className="text-xs">No published versions yet</span>
                          <span className="text-xs text-muted-foreground mt-1">
                            Click Publish to create the first version
                          </span>
                        </div>
                      ) : (
                        <div className="p-2 space-y-1">
                          {deployments.map((deployment) => (
                            <div
                              key={deployment.id}
                              role="button"
                              tabIndex={0}
                              aria-pressed={selectedDeploymentId === deployment.id}
                              onClick={() => { setSelectedDeploymentId(deployment.id); track('workflow_version_changed', { workflow_id: workflowId, deployment_id: deployment.id }); }}
                              onKeyDown={(e) => {
                                if (e.key === 'Enter' || e.key === ' ') {
                                  e.preventDefault()
                                  setSelectedDeploymentId(deployment.id)
                                  track('workflow_version_changed', { workflow_id: workflowId, deployment_id: deployment.id })
                                }
                              }}
                              className={cn(
                                'w-full flex items-center gap-2 sm:gap-3 px-2 sm:px-3 py-2 sm:py-2.5 rounded-lg transition-colors text-left cursor-pointer',
                                selectedDeploymentId === deployment.id
                                  ? 'bg-primary/10 border border-primary/30 focus-visible:bg-primary/15 focus-visible:border-(--border-strong)'
                                  : deployment.is_live
                                  ? 'bg-(--status-success-0)/50 border border-(--status-success-br) hover:bg-(--status-success-0) focus-visible:bg-(--status-success-0)'
                                  : 'hover:bg-fill-2 focus-visible:bg-fill-2 border border-transparent'
                              )}
                            >
                              <div className="flex items-center gap-2.5 min-w-0 flex-1">
                                {deployment.is_live ? (
                                  <CheckCircle2 size={16} strokeWidth={1.5} className={cn(statusTextClass.success, 'shrink-0')} />
                                ) : (
                                  <div className="w-4 h-4 rounded-full border-2 border-fill-2 shrink-0" />
                                )}
                                <div className="min-w-0 flex-1">
                                  <div className="flex items-center gap-2">
                                    <span className={cn(
                                      'text-xs font-mono font-medium',
                                      deployment.is_live ? statusTextClass.success : 'text-foreground'
                                    )}>
                                      v{deployment.version}
                                    </span>
                                    {deployment.is_live && (
                                      <Badge variant="success" className="rounded px-1.5 py-0.5 text-xs uppercase">
                                        Live
                                      </Badge>
                                    )}
                                  </div>
                                  {deployment.deployment_note && (
                                    <p className="text-xs text-muted-foreground truncate mt-0.5">
                                      {deployment.deployment_note}
                                    </p>
                                  )}
                                </div>
                              </div>

                              <div className="flex items-center gap-1 sm:gap-2 shrink-0">
                                <span className="hidden sm:flex text-xs font-mono text-muted-foreground items-center gap-1">
                                  <Clock size={12} strokeWidth={1.5} />
                                  {formatRelativeTime(deployment.created_at)}
                                </span>
                                {!deployment.is_live && (
                                  <div className="flex" onClick={(e) => e.stopPropagation()}>
                                    <Button
                                      type="button"
                                      variant="ghost"
                                      size="icon"
                                      aria-label={`Activate deployment v${deployment.version}`}
                                      aria-busy={activating === deployment.id}
                                      onClick={() => handleActivate(deployment.id)}
                                      disabled={activating === deployment.id}
                                      className="h-6 w-6 text-muted-foreground hover:text-(--status-success-1)"
                                      title="Activate"
                                    >
                                      {activating === deployment.id ? (
                                        <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" aria-hidden="true" />
                                      ) : (
                                        <RotateCcw size={14} strokeWidth={1.5} aria-hidden="true" />
                                      )}
                                    </Button>
                                    <Button
                                      type="button"
                                      variant="ghost"
                                      size="icon"
                                      aria-label={`Delete deployment v${deployment.version}`}
                                      aria-busy={deleting === deployment.id}
                                      onClick={() => setDeleteConfirmId(deployment.id)}
                                      disabled={deleting === deployment.id}
                                      className="h-6 w-6 text-muted-foreground hover:text-destructive"
                                      title="Delete"
                                    >
                                      {deleting === deployment.id ? (
                                        <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" aria-hidden="true" />
                                      ) : (
                                        <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
                                      )}
                                    </Button>
                                  </div>
                                )}
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {/* Schedule Tab */}
              {activeTab === 'schedule' && (
                <div
                  role="tabpanel"
                  id="deployment-tabpanel-schedule"
                  aria-labelledby="deployment-tab-schedule"
                  className="flex-1 min-h-0 overflow-hidden"
                >
                  <ScheduleTab
                    ref={scheduleTabRef}
                    workflowId={workflowId}
                    workflowName={workflowName}
                    hasLiveDeployment={hasLiveDeployment}
                    canEdit={canEdit}
                    onViewChange={setScheduleView}
                    onSubmittingChange={setScheduleSubmitting}
                  />
                </div>
              )}

              {/* API Tab */}
              {activeTab === 'api' && (
                <div
                  role="tabpanel"
                  id="deployment-tabpanel-api"
                  aria-labelledby="deployment-tab-api"
                  className="flex-1 p-3 sm:p-5 overflow-y-auto min-h-0 min-w-0"
                >
                  <div className="space-y-3 sm:space-y-4 min-w-0">
                    {/* SDK Selector */}
                    <div className="space-y-2 sm:space-y-3">
                      <div className="flex items-center gap-2">
                        <div className="w-1 h-3.5 rounded-full bg-primary/60" />
                        <span className="text-2xs font-medium text-muted-foreground uppercase tracking-wider">
                          SDK
                        </span>
                      </div>

                      <div className="flex items-center justify-between gap-2 flex-wrap">
                        <div className="flex gap-1">
                          {[
                            { id: 'curl' as const, label: 'cURL', icon: Terminal },
                            { id: 'python' as const, label: 'Python', icon: FileCode },
                            { id: 'javascript' as const, label: 'JS', icon: Braces },
                          ].map(({ id, label, icon: Icon }) => (
                            <button
                              key={id}
                              onClick={() => setSelectedSDK(id)}
                              className={cn(
                                'flex items-center gap-1 sm:gap-1.5 px-2 sm:px-3 py-1.5 rounded-md text-xs font-medium transition-colors',
                                selectedSDK === id
                                  ? 'bg-primary/10 text-primary focus-visible:bg-primary/15'
                                  : 'text-muted-foreground hover:text-foreground hover:bg-fill-2 focus-visible:text-foreground focus-visible:bg-fill-2'
                              )}
                            >
                              <Icon className="h-3.5 w-3.5" />
                              {label}
                            </button>
                          ))}
                        </div>
                        <button
                          onClick={handleCopyCode}
                          className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs font-medium text-muted-foreground hover:text-foreground hover:bg-fill-2 focus-visible:text-foreground focus-visible:bg-fill-2 transition-colors"
                        >
                          {isCopied ? (
                            <Check size={14} strokeWidth={1.5} className={statusTextClass.success} />
                          ) : (
                            <Copy size={14} strokeWidth={1.5} />
                          )}
                          {isCopied ? 'Copied' : 'Copy'}
                        </button>
                      </div>
                    </div>

                    {/* Code Block */}
                    <div className="rounded-lg bg-fill-2 border border-fill-2 overflow-hidden min-w-0">
                      <div className="max-h-[180px] sm:max-h-[240px] overflow-y-auto overflow-x-auto" style={{ scrollbarWidth: 'thin', scrollbarColor: 'var(--border) transparent' }}>
                        <pre className="p-3 sm:p-4 text-xs leading-[1.7] font-mono text-muted-foreground w-max min-w-full">
                          <code>{codeExamples[selectedSDK]}</code>
                        </pre>
                      </div>
                    </div>

                    <p className="text-xs text-muted-foreground">
                      Replace <span className="text-foreground/80 bg-fill-2 px-1 py-0.5 rounded font-mono">YOUR_API_KEY</span> with your API key from organization settings.
                    </p>
                  </div>
                </div>
              )}

              {/* Footer - Deploy Tab */}
              {activeTab === 'deploy' && (
                <div className="border-t border-fill-2 px-3 sm:px-4 py-2.5 bg-(--bg-surface) shrink-0">
                  <div className="flex justify-end">
                    <Button
                      onClick={handleDeploy}
                      disabled={deploying}
                      size="sm"
                      className="h-8 px-4 text-xs gap-1.5"
                    >
                      {deploying ? (
                        <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" />
                      ) : (
                        <>
                          <Rocket className="h-3 w-3" />
                          {isFirstDeploy ? 'Publish' : 'Publish update'}
                        </>
                      )}
                    </Button>
                  </div>
                </div>
              )}

              {/* Footer - Schedule Tab */}
              {activeTab === 'schedule' && (
                <div className="border-t border-fill-2 px-3 sm:px-4 py-2.5 bg-(--bg-surface) shrink-0">
                  <div className="flex justify-end gap-2">
                    {scheduleView === 'list' ? (
                      // List view: Show + New button
                      <Button
                        onClick={() => scheduleTabRef.current?.handleCreate()}
                        disabled={!canEdit || !hasLiveDeployment}
                        size="sm"
                        className="h-8 px-4 text-xs gap-1.5"
                      >
                        <Plus size={14} strokeWidth={1.5} />
                        New
                      </Button>
                    ) : scheduleView === 'create' || scheduleView === 'edit' ? (
                      // Create/Edit view: Show Cancel and Create/Update buttons
                      <>
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => scheduleTabRef.current?.handleBack()}
                          disabled={scheduleSubmitting}
                          className="h-8 px-4 text-xs"
                        >
                          Cancel
                        </Button>
                        <Button
                          size="sm"
                          onClick={() => scheduleTabRef.current?.handleSubmit()}
                          disabled={scheduleSubmitting}
                          className="h-8 px-4 text-xs gap-1.5"
                        >
                          {scheduleSubmitting && <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" />}
                          {scheduleView === 'edit' ? 'Update' : 'Create'}
                        </Button>
                      </>
                    ) : scheduleView === 'history' ? (
                      // History view: Show Back button
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => scheduleTabRef.current?.handleBack()}
                        className="h-8 px-4 text-xs"
                      >
                        Back
                      </Button>
                    ) : null}
                  </div>
                </div>
              )}

            </div>
          </div>
          {/* Hidden capture canvas - always renders current workflow for schema screenshot */}
          <div
            ref={captureContainerRef}
            className="absolute left-[-9999px] top-0 w-[800px] h-[450px]"
            aria-hidden="true"
          >
            <ReactFlowProvider>
              <MiniCanvasPreview
                schema={workflowSchema}
                label="capture"
              />
            </ReactFlowProvider>
          </div>
        </DialogContent>
      </Dialog>

      {/* Delete Confirmation */}
      <AlertDialog open={!!deleteConfirmId} onOpenChange={(open) => !open && setDeleteConfirmId(null)}>
        <AlertDialogContent className="w-[calc(100vw-2rem)] max-w-[340px]">
          <AlertDialogHeader>
            <AlertDialogTitle className="text-sm">Delete version?</AlertDialogTitle>
            <AlertDialogDescription className="text-xs">
              This action cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel className="h-8 text-xs">Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => deleteConfirmId && handleDelete(deleteConfirmId)}
              className="h-8 text-xs bg-destructive hover:bg-destructive/90"
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}
