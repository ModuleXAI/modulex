// Modified for the self-hosted version of ModuleX.
'use client'

import { nodeCategoryClass, type NodeCategory } from '@/lib/node-colors'
import { cn } from '@/lib/utils'
import { Bot, Boxes, ChevronRight, Wrench } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { AgentConfigSchema } from './visulex-context'

interface WorkflowGraphProps {
  schema: AgentConfigSchema
}

const NODE_COLOR_CLASS = Object.fromEntries(
  Object.entries(nodeCategoryClass).map(([category, colors]) => [
    category,
    cn(colors.bg, colors.border, colors.text)
  ])
) as Record<NodeCategory, string>

interface NodePosition {
  x: number
  y: number
}

interface RenderedNode {
  id: string
  type: string
  label: string
  position: NodePosition
  data: any
  connections: string[]
}

export function WorkflowGraph({ schema }: WorkflowGraphProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [dimensions, setDimensions] = useState({ width: 0, height: 0 })
  const [nodes, setNodes] = useState<RenderedNode[]>([])
  const [hoveredNode, setHoveredNode] = useState<string | null>(null)

  // Update dimensions on resize
  useEffect(() => {
    if (!containerRef.current) return

    const updateDimensions = () => {
      if (containerRef.current) {
        setDimensions({
          width: containerRef.current.offsetWidth,
          height: containerRef.current.offsetHeight
        })
      }
    }

    updateDimensions()
    const resizeObserver = new ResizeObserver(updateDimensions)
    resizeObserver.observe(containerRef.current)

    return () => resizeObserver.disconnect()
  }, [])

  // Process schema into renderable nodes
  useEffect(() => {
    if (!schema.workflow_graph || dimensions.width === 0 || dimensions.height === 0) return

    const graphNodes = schema.workflow_graph.nodes || []
    const graphEdges = schema.workflow_graph.edges || []

    if (graphNodes.length === 0) return

    // Create a map of edges for quick lookup
    const edgeMap = new Map<string, string[]>()
    graphEdges.forEach((edge: any) => {
      const connections = edgeMap.get(edge.source) || []
      connections.push(edge.target)
      edgeMap.set(edge.source, connections)
    })

    // Calculate bounding box from original positions (ignore config values)
    const nodeWidth = 120
    const nodeHeight = 80
    const padding = 40

    // Create a hierarchical layout based on node types and connections
    const levels = new Map<string, number>()
    const getLevelForNode = (nodeId: string, visited = new Set<string>()): number => {
      if (visited.has(nodeId)) return 0
      visited.add(nodeId)

      const incomingEdges = graphEdges.filter((e: any) => e.target === nodeId)
      if (incomingEdges.length === 0) return 0

      const parentLevels = incomingEdges.map((e: any) => getLevelForNode(e.source, visited))
      return Math.max(...parentLevels) + 1
    }

    // Assign levels to all nodes
    graphNodes.forEach((node: any) => {
      levels.set(node.id, getLevelForNode(node.id))
    })

    // Group nodes by level
    const nodesByLevel = new Map<number, any[]>()
    graphNodes.forEach((node: any) => {
      const level = levels.get(node.id) || 0
      const nodesAtLevel = nodesByLevel.get(level) || []
      nodesAtLevel.push(node)
      nodesByLevel.set(level, nodesAtLevel)
    })

    const maxLevel = Math.max(...Array.from(levels.values()))
    const levelCount = maxLevel + 1

    // Calculate available space
    const availableWidth = dimensions.width - (padding * 2)
    const availableHeight = dimensions.height - (padding * 2)

    const horizontalSpacing = levelCount > 1 ? availableWidth / levelCount : availableWidth / 2
    const levelPositions = new Map<number, number>()

    // Convert graph nodes to rendered nodes with calculated positions
    const rendered = graphNodes.map((node: any) => {
      const level = levels.get(node.id) || 0
      const nodesAtThisLevel = nodesByLevel.get(level) || []
      const indexInLevel = nodesAtThisLevel.indexOf(node)
      const levelSize = nodesAtThisLevel.length

      // Calculate X position (horizontal spread by level)
      const x = padding + (level * horizontalSpacing)

      // Calculate Y position (vertical spread within level)
      const verticalSpacing = levelSize > 1 ? availableHeight / levelSize : availableHeight / 2
      const y = padding + (indexInLevel * verticalSpacing) + (verticalSpacing / 2)

      return {
        id: node.id,
        type: node.type,
        label: node.label,
        position: { x, y },
        data: node.data || {},
        connections: edgeMap.get(node.id) || []
      }
    })

    setNodes(rendered)
  }, [schema, dimensions])

  // Draw connections on canvas
  useEffect(() => {
    if (!canvasRef.current || nodes.length === 0) return

    const canvas = canvasRef.current
    const ctx = canvas.getContext('2d')
    if (!ctx) return

    // Set canvas size
    canvas.width = dimensions.width
    canvas.height = dimensions.height

    // Clear canvas
    ctx.clearRect(0, 0, canvas.width, canvas.height)

    // Draw connections
    nodes.forEach(node => {
      node.connections.forEach(targetId => {
        const target = nodes.find(n => n.id === targetId)
        if (!target) return

        // Draw curved line
        ctx.beginPath()
        ctx.strokeStyle = getComputedStyle(document.documentElement).getPropertyValue('--border').trim()
        ctx.lineWidth = 2

        const startX = node.position.x + 60 // Half of node width
        const startY = node.position.y + 40 // Half of node height

        const endX = target.position.x + 60
        const endY = target.position.y + 40

        // Calculate control points for curve
        const dx = endX - startX
        const dy = endY - startY
        const controlX1 = startX + dx * 0.5
        const controlY1 = startY
        const controlX2 = startX + dx * 0.5
        const controlY2 = endY

        ctx.moveTo(startX, startY)
        ctx.bezierCurveTo(controlX1, controlY1, controlX2, controlY2, endX, endY)
        ctx.stroke()

        // Draw arrow head
        const angle = Math.atan2(endY - controlY2, endX - controlX2)
        const arrowLength = 8
        ctx.beginPath()
        ctx.moveTo(endX, endY)
        ctx.lineTo(
          endX - arrowLength * Math.cos(angle - Math.PI / 6),
          endY - arrowLength * Math.sin(angle - Math.PI / 6)
        )
        ctx.moveTo(endX, endY)
        ctx.lineTo(
          endX - arrowLength * Math.cos(angle + Math.PI / 6),
          endY - arrowLength * Math.sin(angle + Math.PI / 6)
        )
        ctx.stroke()
      })
    })
  }, [nodes, dimensions])

  const getNodeIcon = (type: string) => {
    switch (type) {
      case 'agent':
        return <Bot size={16} strokeWidth={1.5} />
      case 'subagent':
        return <Bot size={14} strokeWidth={1.5} />
      case 'tool_cluster':
        return <Wrench size={16} strokeWidth={1.5} />
      default:
        return <Boxes size={16} strokeWidth={1.5} />
    }
  }

  const getNodeColor = (type: string) => {
    const category: NodeCategory = type in nodeCategoryClass ? (type as NodeCategory) : 'unknown'
    return NODE_COLOR_CLASS[category]
  }

  return (
    <div ref={containerRef} className="absolute inset-0 w-full h-full overflow-hidden bg-background/50">
      {/* Canvas for connections */}
      <canvas
        ref={canvasRef}
        className="absolute inset-0 pointer-events-none"
        style={{ width: dimensions.width, height: dimensions.height }}
      />

      {/* Nodes */}
      <div className="absolute inset-0 w-full h-full pointer-events-none">
        {nodes.map(node => (
          <div
            key={node.id}
            className={cn(
              'absolute transition-colors duration-200 pointer-events-auto',
              hoveredNode === node.id ? 'z-10 scale-105' : 'z-0'
            )}
            style={{
              left: node.position.x,
              top: node.position.y,
              transform: 'translate(-50%, -50%)'
            }}
            onMouseEnter={() => setHoveredNode(node.id)}
            onMouseLeave={() => setHoveredNode(null)}
          >
            <div
              className={cn(
                'min-w-[120px] px-3 py-2 rounded-lg border-2 shadow-xs',
                'backdrop-blur-xs transition-colors duration-200',
                'hover:shadow-md cursor-pointer pointer-events-auto',
                getNodeColor(node.type),
                hoveredNode === node.id && 'shadow-lg'
              )}
            >
              <div className="flex items-center gap-2 mb-1">
                {getNodeIcon(node.type)}
                <span className="text-xs font-medium line-clamp-1">
                  {node.label}
                </span>
              </div>
              {node.data.description && (
                <div className="text-xs text-muted-foreground line-clamp-2 mt-1">
                  {node.data.description}
                </div>
              )}
              {node.data.capabilities_count && (
                <div className="text-xs mt-1 flex items-center gap-1">
                  <span className="font-medium">{node.data.capabilities_count}</span>
                  <span className="text-muted-foreground">capabilities</span>
                </div>
              )}
              {node.data.tool_count && (
                <div className="text-xs mt-1 flex items-center gap-1">
                  <span className="font-medium">{node.data.tool_count}</span>
                  <span className="text-muted-foreground">tools</span>
                </div>
              )}
            </div>

            {/* Connection indicators */}
            {node.connections.length > 0 && (
              <div className="absolute -right-2 top-1/2 -translate-y-1/2">
                <ChevronRight size={14} strokeWidth={1.5} className="text-muted-foreground" />
              </div>
            )}
          </div>
        ))}
      </div>

      {/* Info overlay */}
      {hoveredNode && (
        <div className="absolute top-2 left-2 right-2 p-2 bg-(--bg-overlay) border border-fill-2 rounded-md shadow-lg pointer-events-none z-50">
          <div className="text-xs text-muted-foreground">
            {(() => {
              const node = nodes.find(n => n.id === hoveredNode)
              if (!node) return null

              if (node.type === 'agent') {
                return (
                  <div>
                    <div className="font-medium text-foreground mb-1">Main Agent</div>
                    <div>Model: {schema.model.model_name}</div>
                    <div>Capabilities: {node.data.capabilities_count}</div>
                  </div>
                )
              } else if (node.type === 'subagent') {
                return (
                  <div>
                    <div className="font-medium text-foreground mb-1">{node.label}</div>
                    <div>{node.data.description}</div>
                  </div>
                )
              } else if (node.type === 'tool_cluster') {
                return (
                  <div>
                    <div className="font-medium text-foreground mb-1">MCP Tools</div>
                    <div>{node.data.tool_count} tools available</div>
                    {node.data.servers && (
                      <div className="mt-1">Servers: {node.data.servers.join(', ')}</div>
                    )}
                  </div>
                )
              }
            })()}
          </div>
        </div>
      )}
    </div>
  )
}
