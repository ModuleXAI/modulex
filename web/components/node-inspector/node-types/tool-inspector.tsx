"use client";

import { memo, useCallback, useMemo } from "react";
import { Label } from "@/components/ui/label";
import { Separator } from "@/components/ui/separator";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { NodeCredentialSelector } from "@/components/node-credential-selector";
import { ParamField } from "@/components/workflow/param-field";
import { extractActionParams, normalizeParamDef } from "@/lib/workflow/param-schema";
import { SectionWrapper } from "../sections/section-wrapper";
import { Wrench, Settings } from "lucide-react";
import { ToolLogo } from "@/components/ui/tool-logo";
import type { NodeInspectorWithToolsProps } from "../inspector-shell";

export interface ToolInspectorProps extends NodeInspectorWithToolsProps {}

function ToolInspectorComponent({
  node,
  onUpdate,
  disabled,
  availableOutputs,
  providers,
  inactiveProviders,
  credentials,
  onAddCredential,
  tools,
}: ToolInspectorProps) {
  const nodeData = node.data as Record<string, any>;
  const config = (nodeData?.tool_config || {}) as Record<string, any>;
  const tool = (config.tool || {}) as Record<string, any>;
  const inputMapping = (config.input_mapping || {}) as Record<string, any>;

  const updateConfig = useCallback(
    (updates: Record<string, any>) => {
      onUpdate({
        tool_config: { ...config, ...updates },
      });
    },
    [config, onUpdate]
  );

  const updateTool = useCallback(
    (updates: Record<string, any>) => {
      updateConfig({ tool: { ...tool, ...updates } });
    },
    [tool, updateConfig]
  );

  const updateInputMapping = useCallback(
    (key: string, value: any) => {
      updateConfig({
        input_mapping: { ...inputMapping, [key]: value },
      });
    },
    [inputMapping, updateConfig]
  );

  // Check if this is an MCP Server integration
  const isMCPServer = tool.integration_name === "mcp_server";

  // Get selected tool definition
  const selectedToolDef = useMemo(() => {
    return tools.find((t) => t.name === tool.integration_name);
  }, [tools, tool.integration_name]);

  // Get tool credentials
  const toolCredentials = useMemo(() => {
    return tool.integration_name
      ? credentials.getCredentialsForIntegration(tool.integration_name)
      : [];
  }, [tool.integration_name, credentials]);

  // Get selected credential for MCP Server
  const selectedCredential = useMemo(() => {
    if (!isMCPServer || !tool.credential_id) return null;
    return toolCredentials.find((c) => c.credential_id === tool.credential_id);
  }, [isMCPServer, tool.credential_id, toolCredentials]);

  // Get available actions - from credential metadata for MCP Server, from tool definition otherwise
  const availableActions = useMemo(() => {
    if (isMCPServer) {
      // For MCP Server, get actions from selected credential's metadata
      if (!selectedCredential?.credentials_metadata?.tools) return [];
      return selectedCredential.credentials_metadata.tools.map((mcpTool) => ({
        name: mcpTool.name,
        display_name: mcpTool.name,
        description: mcpTool.description,
        inputSchema: mcpTool.input_schema || {},
      }));
    }
    // For regular integrations, use tool definition actions
    return selectedToolDef?.actions || [];
  }, [isMCPServer, selectedCredential, selectedToolDef]);

  // Get selected action
  const selectedAction = useMemo(() => {
    return availableActions.find((a) => a.name === tool.service_name);
  }, [availableActions, tool.service_name]);

  // Regular integrations expose `parameters` (flat); MCP servers expose
  // `inputSchema` (JSON Schema). Both represent the action's parameter shape.
  const actionParams = useMemo(() => {
    const schema =
      (selectedAction as any)?.parameters ?? (selectedAction as any)?.inputSchema;
    const raw = extractActionParams(schema);
    return Object.entries(raw).map(([name, def]) => normalizeParamDef(name, def));
  }, [selectedAction]);

  return (
    <div className="space-y-4 min-w-0">
      {/* Tool Selection */}
      <SectionWrapper title="Tool Action" icon={<Wrench size={16} strokeWidth={1.5} />} defaultOpen>
        <div className="space-y-4 min-w-0">
          {/* Integration selector */}
          <div className="space-y-2 overflow-hidden">
            <Label htmlFor="tool-integration" className="text-xs text-muted-foreground">
              Integration
            </Label>
            <Select
              value={tool.integration_name || ""}
              onValueChange={(value) => {
                updateTool({
                  integration_name: value,
                  service_name: undefined,
                });
              }}
              disabled={disabled}
            >
              <SelectTrigger id="tool-integration" className="h-9 min-w-0">
                <SelectValue placeholder="Select integration">
                  {selectedToolDef && (
                    <div className="flex items-center gap-2 min-w-0">
                      <ToolLogo
                        toolName={tool.integration_name}
                        logo={selectedToolDef.logo}
                        alt={selectedToolDef.display_name}
                        size="md"
                        className="flex-shrink-0"
                      />
                      <span className="text-xs truncate" title={selectedToolDef.display_name}>
                        {selectedToolDef.display_name}
                      </span>
                    </div>
                  )}
                </SelectValue>
              </SelectTrigger>
              <SelectContent>
                {tools.map((t) => (
                  <SelectItem key={t.name} value={t.name}>
                    <div className="flex items-center gap-2">
                      <ToolLogo
                        toolName={t.name}
                        logo={t.logo}
                        alt={t.display_name}
                        size="md"
                      />
                      <span>{t.display_name}</span>
                    </div>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          {/* MCP Server: Show credential selector first */}
          {isMCPServer && tool.integration_name && (
            <>
              <Separator />
              <div className="space-y-2 overflow-hidden">
                <Label className="text-xs text-muted-foreground">
                  MCP Servers
                </Label>
                <NodeCredentialSelector
                  integrationName={tool.integration_name}
                  credentials={toolCredentials}
                  value={tool.credential_id}
                  onChange={(credId) => {
                    // When MCP Server changes, clear the action
                    updateTool({ credential_id: credId, service_name: undefined });
                  }}
                  onAddCredential={() => onAddCredential(tool.integration_name)}
                  disabled={disabled}
                  isMCPServer
                />
              </div>
            </>
          )}

          {/* Action selector */}
          {/* For MCP Server: show only if credential is selected */}
          {/* For regular integrations: show if tool definition exists */}
          {(isMCPServer ? selectedCredential && availableActions.length > 0 : selectedToolDef) && (
            <div className="space-y-2 overflow-hidden">
              <Label htmlFor="tool-action" className="text-xs text-muted-foreground">Action</Label>
              <Select
                value={tool.service_name || ""}
                onValueChange={(value) => updateTool({ service_name: value })}
                disabled={disabled}
              >
                <SelectTrigger id="tool-action" className="h-9 min-w-0">
                  <SelectValue placeholder="Select action" />
                </SelectTrigger>
                <SelectContent>
                  {availableActions.map((action) => (
                    <SelectItem key={action.name} value={action.name}>
                      {action.display_name || action.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}

          {/* Regular integration: Credential selector */}
          {!isMCPServer && tool.integration_name && (
            <>
              <Separator />
              <div className="space-y-2 overflow-hidden">
                <Label className="text-xs text-muted-foreground">
                  Credential
                </Label>
                <NodeCredentialSelector
                  integrationName={tool.integration_name}
                  credentials={toolCredentials}
                  value={tool.credential_id}
                  onChange={(credId) => updateTool({ credential_id: credId })}
                  onAddCredential={() => onAddCredential(tool.integration_name)}
                  disabled={disabled}
                />
              </div>
            </>
          )}
        </div>
      </SectionWrapper>

      {/* Parameters Section */}
      {selectedAction && actionParams.length > 0 && (
        <SectionWrapper title="Parameters" icon={<Settings size={16} strokeWidth={1.5} />} defaultOpen>
          <div className="space-y-4 min-w-0">
            {actionParams.map((def) => (
              <ParamField
                key={`${node.id}-${def.name}`}
                def={def}
                value={inputMapping[def.name]}
                onChange={(value) => updateInputMapping(def.name, value)}
                outputs={availableOutputs}
                disabled={disabled}
              />
            ))}
          </div>
        </SectionWrapper>
      )}
    </div>
  );
}

export const ToolInspector = memo(ToolInspectorComponent);
