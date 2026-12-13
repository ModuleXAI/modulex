'use client'

import { Checkbox } from '@/components/ui/checkbox'
import { cn } from '@/lib/utils'
import {
  MCP_BUILTIN_TOOL_NAMES,
  type McpBuiltinToolName,
} from '@/types/mcp-publishing'

const BUILTIN_DETAILS: Record<
  McpBuiltinToolName,
  { label: string }
> = {
  workflows_list_available: { label: 'List available workflows' },
  files_list: { label: 'List files' },
  files_get_content: { label: 'Get file content' },
  files_write_text: { label: 'Write text file' },
  files_append_text: { label: 'Append text file' },
  knowledge_list: { label: 'List knowledge' },
  knowledge_search: { label: 'Search knowledge' },
}

interface McpBuiltinSelectorProps {
  value: McpBuiltinToolName[]
  onChange: (value: McpBuiltinToolName[]) => void
  disabled?: boolean
}

export function McpBuiltinSelector({
  value,
  onChange,
  disabled = false,
}: McpBuiltinSelectorProps) {
  return (
    <div>
      <div className="grid gap-x-1 sm:grid-cols-3">
        {MCP_BUILTIN_TOOL_NAMES.map(name => {
          const checked = value.includes(name)
          const detail = BUILTIN_DETAILS[name]
          return (
            <label
              key={name}
              className={cn(
                'flex min-h-7 items-center gap-1.5 rounded-md px-1.5 text-xs hover:bg-fill-2',
                disabled && 'pointer-events-none text-(--text-tier-3)'
              )}
            >
              <Checkbox
                checked={checked}
                disabled={disabled}
                onCheckedChange={next =>
                  onChange(
                    next
                      ? [...value, name]
                      : value.filter(selected => selected !== name)
                  )
                }
                aria-label={detail.label}
              />
              <span className="min-w-0 truncate text-(--text-primary)" title={detail.label}>
                {detail.label}
              </span>
            </label>
          )
        })}
      </div>
      <p className="mt-1 text-2xs leading-4 text-(--text-secondary)">
        Enabled tools are available to every active server key. File writes use existing organization quotas.
      </p>
    </div>
  )
}
