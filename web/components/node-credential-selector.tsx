// Modified for the self-hosted version of ModuleX.
'use client';

import { isPublicTool } from '@/lib/public-tools'
import { cn } from '@/lib/utils';
import { statusBorderClass, statusTextClass } from '@/lib/status-styles';
import { AlertTriangle, Check, ChevronDown, Key, Plus } from 'lucide-react';
import { useId, useState } from 'react';
import { Popover, PopoverContent, PopoverTrigger } from './ui/popover';
import { Button } from './ui/button';
import { Separator } from './ui/separator';
import { useWorkflowResponsive } from '@/hooks/use-workflow-responsive';
import type { Credential } from '@/types/credentials';

// QA 2026-07-15: node-config dropdowns share ONE trigger standard — the
// SelectTrigger h-9 chrome (surface-trigger + ChevronDown 14). Supersedes the
// design-system.md "ChevronsUpDown at 16 on inspector selects" Figma note.
const fieldTriggerClass = cn(
  'surface-trigger flex h-9 w-full min-w-0 items-center justify-between gap-2 overflow-hidden',
  'rounded-[10px] px-3 text-left text-sm'
);

interface NodeCredentialSelectorProps {
  integrationName: string;
  credentials: Credential[];
  value?: string | null;
  onChange: (credentialId: string | null) => void;
  onAddCredential?: () => void;
  disabled?: boolean;
  isMCPServer?: boolean;
}

export function NodeCredentialSelector({
  integrationName,
  credentials,
  value,
  onChange,
  onAddCredential,
  disabled = false,
  isMCPServer = false,
}: NodeCredentialSelectorProps) {
  const { isTablet, isMobile } = useWorkflowResponsive();
  const isCompact = isTablet || isMobile;

  const [open, setOpen] = useState(false);
  const popoverId = useId();

  if (isPublicTool(integrationName)) {
    return <p className="text-xs text-muted-foreground">Public API · No key required</p>;
  }
  const hasCredentials = credentials.length > 0;
  const selectedCredential = credentials.find((c) => c.credential_id === value);
  // For MCP Server, don't use default credential
  const defaultCredential = isMCPServer ? undefined : credentials.find((c) => c.is_default);
  const isUsingDefault = !isMCPServer && !value && hasCredentials;

  // Get display text for the button - shorter in compact mode
  const getDisplayText = () => {
    if (selectedCredential) {
      return selectedCredential.display_name;
    }
    if (defaultCredential) {
      // In compact mode, just show "Default" without the credential name
      return isCompact ? "Default" : `Default (${defaultCredential.display_name})`;
    }
    return isMCPServer ? "Select MCP Server" : "Select credential";
  };

  const handleSelect = (credentialId: string | null) => {
    onChange(credentialId);
    setOpen(false);
  };

  // No integration chosen yet: the row still renders, disabled, so the
  // Credential field keeps its place in the form (Figma shows it always).
  if (!integrationName) {
    return (
      <button
        type="button"
        role="combobox"
        aria-expanded={false}
        aria-controls={popoverId}
        disabled
        className={fieldTriggerClass}
      >
        <div className="flex items-center gap-2 min-w-0 overflow-hidden flex-1">
          <Key size={17} strokeWidth={1.5} className="flex-shrink-0 text-(--peek-muted)" />
          <span className="truncate text-(--peek-muted)">
            {isMCPServer ? "Select MCP Server" : "Select credential"}
          </span>
        </div>
        <ChevronDown size={14} strokeWidth={1.5} className="shrink-0 opacity-50" aria-hidden="true" />
      </button>
    );
  }

  // No credentials available
  if (!hasCredentials) {
    return (
      <button
        type="button"
        disabled={disabled}
        onClick={onAddCredential}
        className={cn(fieldTriggerClass, "text-destructive hover:bg-destructive/10")}
      >
        <div className="flex items-center gap-2 min-w-0">
          <Key size={17} strokeWidth={1.5} className="flex-shrink-0" />
          <span className="truncate">
            {isCompact
              ? "Add"
              : isMCPServer
                ? "Add MCP Server"
                : "Add Credential"
            }
          </span>
        </div>
        <Plus size={14} strokeWidth={2} className="flex-shrink-0" />
      </button>
    );
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild onPointerDown={(e) => e.stopPropagation()}>
        <button
          type="button"
          role="combobox"
          aria-expanded={open}
          aria-controls={popoverId}
          disabled={disabled}
          className={cn(
            fieldTriggerClass,
            isUsingDefault && statusBorderClass.warning
          )}
          onPointerDown={(e) => e.stopPropagation()}
        >
          <div className="flex items-center gap-2 min-w-0 overflow-hidden flex-1">
            <Key size={17} strokeWidth={1.5} className="flex-shrink-0 text-(--peek-muted)" />
            <span
              className={cn(
                "min-w-0 truncate",
                !selectedCredential && "text-(--peek-muted)"
              )}
              title={getDisplayText()}
            >
              {getDisplayText()}
            </span>
            {!selectedCredential && defaultCredential && (
              <AlertTriangle size={12} strokeWidth={1.5} className={cn(statusTextClass.warning, "flex-shrink-0")} />
            )}
          </div>
          <ChevronDown size={14} strokeWidth={1.5} className="shrink-0 opacity-50" aria-hidden="true" />
        </button>
      </PopoverTrigger>
      <PopoverContent
        id={popoverId}
        className="w-80 p-0"
        align="start"
        onOpenAutoFocus={(e) => e.preventDefault()}
      >
        <div className="px-3 py-2 border-b border-fill-2">
          <div className="text-sm font-medium">
            {isMCPServer ? "Select MCP Server" : "Select Credential"}
          </div>
          <div className="text-xs text-muted-foreground mt-0.5">
            {isMCPServer
              ? "Choose an MCP Server to use"
              : `Choose a credential for ${integrationName}`
            }
          </div>
        </div>
        <div
          className="max-h-[300px] overflow-y-auto pr-1"
          onWheel={(e) => e.stopPropagation()}
        >
          <div className="p-2">
            {/* Use Default Option - Not shown for MCP Server */}
            {!isMCPServer && defaultCredential && (
              <>
                <button
                  type="button"
                  onClick={() => handleSelect(null)}
                  aria-pressed={!value}
                  data-selected={!value || undefined}
                  className="menu-item w-full flex items-center justify-between px-2 py-2 text-sm rounded-md"
                >
                  <div className="flex min-w-0 flex-1 items-center gap-2">
                    <Key size={14} strokeWidth={1.5} className="shrink-0 text-muted-foreground" />
                    <div className="flex min-w-0 flex-col items-start">
                      <span className="text-xs font-medium">Use default</span>
                      <span
                        className="max-w-full truncate text-xs text-muted-foreground"
                        title={defaultCredential.display_name}
                      >
                        {defaultCredential.display_name}
                      </span>
                    </div>
                    <AlertTriangle size={12} strokeWidth={1.5} className={cn(statusTextClass.warning, "ml-1 shrink-0")} />
                  </div>
                  {!value && <Check size={14} strokeWidth={1.5} className="shrink-0 text-primary" />}
                </button>
                <Separator className="my-2 opacity-30" />
              </>
            )}

            {/* Credential List — the default is already represented by the
                "Use default" option above, so exclude it here to avoid showing it
                twice. Keep it only if it's explicitly pinned as the current value
                (so that selection still renders). */}
            {credentials
              .filter((credential) => !credential.is_default || credential.credential_id === value)
              .map((credential) => {
              const isSelected = credential.credential_id === value;

              return (
                <button
                  key={credential.credential_id}
                  type="button"
                  onClick={() => handleSelect(credential.credential_id)}
                  aria-pressed={isSelected}
                  data-selected={isSelected || undefined}
                  className="menu-item w-full flex items-center justify-between px-2 py-2 text-sm rounded-md"
                >
                  <div className="flex min-w-0 flex-1 items-center gap-2">
                    <Key size={14} strokeWidth={1.5} className="shrink-0 text-muted-foreground" />
                    <div className="flex min-w-0 flex-col items-start">
                      <span
                        className="max-w-full truncate text-xs font-medium"
                        title={credential.display_name}
                      >
                        {credential.display_name}
                      </span>
                      <span className="max-w-full truncate text-xs text-muted-foreground">
                        {credential.auth_type}
                        {credential.is_default && ' • default'}
                      </span>
                    </div>
                  </div>
                  {isSelected && <Check size={14} strokeWidth={1.5} className="shrink-0 text-primary" />}
                </button>
              );
            })}
          </div>
        </div>

        {/* Add Credential Button */}
        {onAddCredential && (
          <>
            <Separator />
            <div className="p-2">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  setOpen(false);
                  onAddCredential();
                }}
                className="w-full justify-start gap-2 text-xs"
              >
                <Plus size={14} strokeWidth={2} />
                {isMCPServer ? "Add MCP Server" : "Add Credential"}
              </Button>
            </div>
          </>
        )}
      </PopoverContent>
    </Popover>
  );
}
