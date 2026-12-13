'use client';

import { cn } from '@/lib/utils';
import { Check, ChevronDown, ChevronRight, Search, Wrench, X } from 'lucide-react';
import { ToolLogo } from './ui/tool-logo';
import { useState, useMemo } from 'react';
import { Popover, PopoverContent, PopoverTrigger } from './ui/popover';
import { Button } from './ui/button';
import { Input } from './ui/input';
import { Separator } from './ui/separator';
import { Checkbox } from './ui/checkbox';
import { Badge } from './ui/badge';
import type { ToolDefinition, ToolAction } from '@/lib/drafts/types';

export interface SelectedTool {
  integration_name: string;
  service_name: string;
}

interface NodeToolSelectorProps {
  tools: ToolDefinition[];
  value: SelectedTool[];
  onChange: (tools: SelectedTool[]) => void;
  multiple?: boolean;
  disabled?: boolean;
}

export function NodeToolSelector({
  tools,
  value,
  onChange,
  multiple = false,
  disabled = false,
}: NodeToolSelectorProps) {
  const [open, setOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [expandedTools, setExpandedTools] = useState<Set<string>>(new Set());

  // Filter tools based on search
  const filteredTools = useMemo(() => {
    if (!searchQuery) return tools;
    const query = searchQuery.toLowerCase();
    return tools.filter(
      (tool) =>
        tool.name.toLowerCase().includes(query) ||
        tool.display_name.toLowerCase().includes(query) ||
        tool.actions?.some((action) =>
          action.name.toLowerCase().includes(query) ||
          action.description?.toLowerCase().includes(query)
        )
    );
  }, [tools, searchQuery]);

  const isActionSelected = (integrationName: string, serviceName: string) => {
    return value.some(
      (v) => v.integration_name === integrationName && v.service_name === serviceName
    );
  };

  const toggleExpand = (toolName: string) => {
    setExpandedTools((prev) => {
      const next = new Set(prev);
      if (next.has(toolName)) {
        next.delete(toolName);
      } else {
        next.add(toolName);
      }
      return next;
    });
  };

  const handleSelectAction = (integrationName: string, action: ToolAction) => {
    const serviceName = action.name;
    const isSelected = isActionSelected(integrationName, serviceName);

    if (multiple) {
      if (isSelected) {
        onChange(
          value.filter(
            (v) => !(v.integration_name === integrationName && v.service_name === serviceName)
          )
        );
      } else {
        onChange([...value, { integration_name: integrationName, service_name: serviceName }]);
      }
    } else {
      onChange([{ integration_name: integrationName, service_name: serviceName }]);
      setOpen(false);
    }
  };

  // Get display text
  const getDisplayText = () => {
    if (value.length === 0) {
      return multiple ? 'Select tools…' : 'Select tool…';
    }

    if (multiple) {
      return `${value.length} tool${value.length > 1 ? 's' : ''} selected`;
    }

    const selected = value[0];
    const tool = tools.find((t) => t.name === selected.integration_name);
    const action = tool?.actions?.find((a) => a.name === selected.service_name);
    return `${tool?.display_name || selected.integration_name}: ${action?.display_name || action?.name || selected.service_name}`;
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild onPointerDown={(e) => e.stopPropagation()}>
        <Button
          variant="outline"
          role="combobox"
          aria-expanded={open}
          disabled={disabled}
          className="w-full justify-between text-xs h-8"
          onPointerDown={(e) => e.stopPropagation()}
        >
          <div className="flex min-w-0 flex-1 items-center gap-2 overflow-hidden">
            <Wrench size={14} strokeWidth={1.5} className="shrink-0" />
            <span className="min-w-0 truncate" title={getDisplayText()}>
              {getDisplayText()}
            </span>
          </div>
          <ChevronDown size={14} strokeWidth={1.5} className="ml-2 shrink-0 opacity-50" />
        </Button>
      </PopoverTrigger>
      <PopoverContent
        className="w-96 p-0"
        align="start"
        onOpenAutoFocus={(e) => e.preventDefault()}
      >
        <div className="px-3 py-2 border-b border-fill-2">
          <div className="text-sm font-medium">
            {multiple ? 'Select tools' : 'Select tool'}
          </div>
          <div className="text-xs text-muted-foreground mt-0.5">
            {multiple
              ? 'Choose one or more tools for this agent'
              : 'Choose a tool action for this node'}
          </div>
        </div>

        {/* Search */}
        <div className="p-2 border-b border-fill-2">
          <div className="relative">
            <Search size={14} strokeWidth={1.5} className="absolute left-2 top-1/2 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
            <Input
              type="search"
              name="toolSelectSearch"
              autoComplete="off"
              spellCheck={false}
              aria-label="Search tools"
              placeholder="Search tools…"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="pl-8 h-8 text-xs"
            />
          </div>
        </div>

        <div
          className="max-h-[400px] overflow-y-auto"
          onWheel={(e) => e.stopPropagation()}
        >
          <div className="p-2">
            {/* Selected tools pinned on top (agent QA 2026-07-19): shown as
                selected (check), click removes — hover flips check to an X. */}
            {multiple && value.length > 0 && (
              <div className="mb-2 border-b border-fill-2 pb-2">
                <div className="px-2 pb-1 text-[10px] font-medium uppercase tracking-wider text-muted-foreground">
                  Selected
                </div>
                {value.map((v) => {
                  const tool = tools.find((t) => t.name === v.integration_name);
                  const action = tool?.actions?.find((a) => a.name === v.service_name);
                  return (
                    <button
                      key={`${v.integration_name}:${v.service_name}`}
                      type="button"
                      title="Remove tool"
                      onClick={() =>
                        onChange(
                          value.filter(
                            (s) =>
                              !(
                                s.integration_name === v.integration_name &&
                                s.service_name === v.service_name
                              )
                          )
                        )
                      }
                      className="group/selected flex w-full items-center gap-2 rounded-md px-2 py-1.5 transition-colors hover:bg-fill-2 focus-visible:bg-fill-2 focus:outline-none"
                    >
                      <ToolLogo
                        toolName={v.integration_name}
                        logo={tool?.logo}
                        alt={tool?.display_name || v.integration_name}
                        size="md"
                      />
                      <span className="min-w-0 flex-1 truncate text-left text-xs font-medium">
                        {tool?.display_name || v.integration_name}
                        <span className="font-normal text-muted-foreground">
                          {' '}· {action?.display_name || action?.name || v.service_name}
                        </span>
                      </span>
                      <Check
                        size={14}
                        strokeWidth={2}
                        aria-hidden="true"
                        className="shrink-0 text-primary group-hover/selected:hidden group-focus-visible/selected:hidden"
                      />
                      <X
                        size={14}
                        strokeWidth={2}
                        aria-hidden="true"
                        className="hidden shrink-0 text-destructive group-hover/selected:block group-focus-visible/selected:block"
                      />
                    </button>
                  );
                })}
              </div>
            )}
            {filteredTools.length === 0 ? (
              <div className="py-8 text-center text-xs text-muted-foreground">
                No tools found
              </div>
            ) : (
              filteredTools.map((tool) => {
                const isExpanded = expandedTools.has(tool.name);
                const hasActions = tool.actions && tool.actions.length > 0;
                const selectedActionsCount = value.filter(
                  (v) => v.integration_name === tool.name
                ).length;

                return (
                  <div key={tool.name} className="mb-1">
                    {/* Tool Header */}
                    <button
                      onClick={() => hasActions && toggleExpand(tool.name)}
                      className={cn(
                        'w-full flex items-center gap-2 px-2 py-1.5 rounded-md transition-colors',
                        'hover:bg-fill-2',
                        'focus-visible:bg-accent focus-visible:text-accent-foreground',
                        isExpanded && 'bg-accent/50'
                      )}
                    >
                      {hasActions && (
                        <ChevronRight
                          size={14}
                          strokeWidth={1.5}
                          className={cn(
                            'shrink-0 transition-transform',
                            isExpanded && 'rotate-90'
                          )}
                        />
                      )}
                      <ToolLogo
                        toolName={tool.name}
                        logo={tool.logo}
                        alt={tool.display_name}
                        size="md"
                      />
                      <span className="text-xs font-medium flex-1 text-left">
                        {tool.display_name}
                      </span>
                      {selectedActionsCount > 0 && (
                        <Badge variant="secondary" className="text-2xs px-1.5 py-0">
                          {selectedActionsCount}
                        </Badge>
                      )}
                    </button>

                    {/* Actions List */}
                    {isExpanded && hasActions && (
                      <div className="ml-6 mt-1 space-y-0.5">
                        {tool.actions!.map((action) => {
                          const isSelected = isActionSelected(tool.name, action.name);

                          return (
                            <button
                              key={action.name}
                              onClick={() => handleSelectAction(tool.name, action)}
                              className={cn(
                                'w-full flex items-center gap-2 px-2 py-1.5 rounded-md transition-colors text-left',
                                'hover:bg-fill-2',
                                'focus-visible:bg-accent focus-visible:text-accent-foreground',
                                isSelected && 'bg-accent text-accent-foreground'
                              )}
                            >
                              {multiple ? (
                                <Checkbox
                                  checked={isSelected}
                                  className="h-3.5 w-3.5"
                                  onClick={(e) => e.stopPropagation()}
                                  onCheckedChange={() =>
                                    handleSelectAction(tool.name, action)
                                  }
                                />
                              ) : (
                                <div className="w-3.5" />
                              )}
                              <div className="flex-1 min-w-0">
                                <div className="text-xs font-medium truncate">
                                  {action.display_name || action.name}
                                </div>
                                {action.description && (
                                  <div className="text-xs text-muted-foreground truncate">
                                    {action.description}
                                  </div>
                                )}
                              </div>
                              {isSelected && !multiple && (
                                <Check size={14} strokeWidth={1.5} className="text-primary shrink-0" />
                              )}
                            </button>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>

        {/* Selected Tools Summary (for multiple) */}
        {multiple && value.length > 0 && (
          <>
            <Separator />
            <div className="p-2">
              <div className="text-xs text-muted-foreground mb-2">
                Selected ({value.length}):
              </div>
              <div className="flex flex-wrap gap-1">
                {value.map((v) => {
                  const tool = tools.find((t) => t.name === v.integration_name);
                  return (
                    <Badge
                      key={`${v.integration_name}-${v.service_name}`}
                      variant="secondary"
                      className="text-xs gap-1"
                    >
                      {tool?.display_name || v.integration_name}: {v.service_name}
                      <button
                        type="button"
                        aria-label={`Remove ${tool?.display_name || v.integration_name} ${v.service_name}`}
                        onClick={() =>
                          onChange(
                            value.filter(
                              (val) =>
                                !(
                                  val.integration_name === v.integration_name &&
                                  val.service_name === v.service_name
                                )
                            )
                          )
                        }
                        className="ml-1 hover:text-destructive focus-visible:text-destructive rounded"
                      >
                        <span aria-hidden="true">×</span>
                      </button>
                    </Badge>
                  );
                })}
              </div>
            </div>
          </>
        )}
      </PopoverContent>
    </Popover>
  );
}
