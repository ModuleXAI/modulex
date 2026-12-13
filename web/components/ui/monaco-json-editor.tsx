// Modified for the self-hosted version of ModuleX.
"use client";

import { useCallback, useState, useEffect } from "react";
import dynamic from "next/dynamic";
import type { OnMount, OnChange } from "@monaco-editor/react";
import { useTheme } from "next-themes";

// Code-split the Monaco editor: it is only shown inside conditionally-opened
// node inspectors / the structured-output builder, so defer its (large) chunk
// until a JSON editor actually mounts. ssr:false — Monaco is DOM-only.
const Editor = dynamic(
  () => import("@/lib/local-editor").then((m) => m.default),
  { ssr: false }
);
import { statusTextClass } from "@/lib/status-styles";
import { cn } from "@/lib/utils";
import { AlertCircle, Check } from "lucide-react";

interface MonacoJsonEditorProps {
  value: string;
  onChange: (value: string) => void;
  height?: string | number;
  className?: string;
  placeholder?: string;
  disabled?: boolean;
  showValidation?: boolean;
  fontSize?: number;
  lineHeight?: number;
}

export function MonacoJsonEditor({
  value,
  onChange,
  height = 200,
  className,
  placeholder = "Enter JSON…",
  disabled = false,
  showValidation = true,
  fontSize = 12,
  lineHeight,
}: MonacoJsonEditorProps) {
  const { theme, resolvedTheme } = useTheme();
  const [isValid, setIsValid] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [mounted, setMounted] = useState(false);

  // Ensure value is always a string (handle objects, arrays, null, undefined)
  const stringValue = typeof value === 'string' ? value : (value != null ? JSON.stringify(value, null, 2) : '');

  // Handle hydration
  useEffect(() => {
    setMounted(true);
  }, []);

  // Validate JSON whenever value changes
  useEffect(() => {
    if (!stringValue || stringValue.trim() === "") {
      setIsValid(true);
      setError(null);
      return;
    }

    try {
      JSON.parse(stringValue);
      setIsValid(true);
      setError(null);
    } catch (e) {
      setIsValid(false);
      setError(e instanceof Error ? e.message : "Invalid JSON");
    }
  }, [stringValue]);

  const handleEditorChange: OnChange = useCallback(
    (newValue) => {
      onChange(newValue || "");
    },
    [onChange]
  );

  const handleEditorMount: OnMount = useCallback((editor, monaco) => {
    // Configure JSON language settings
    monaco.languages.json.jsonDefaults.setDiagnosticsOptions({
      validate: true,
      schemas: [],
      allowComments: false,
      trailingCommas: "error",
    });

    // Auto-format on paste
    editor.onDidPaste(() => {
      setTimeout(() => {
        editor.getAction("editor.action.formatDocument")?.run();
      }, 100);
    });
  }, []);

  // Format JSON on blur
  const handleFormat = useCallback(() => {
    if (!stringValue || stringValue.trim() === "") return;

    try {
      const parsed = JSON.parse(stringValue);
      const formatted = JSON.stringify(parsed, null, 2);
      if (formatted !== stringValue) {
        onChange(formatted);
      }
    } catch {
      // Don't format if invalid
    }
  }, [stringValue, onChange]);

  // Determine the Monaco theme — anything not light (dark, midnight) is dark
  const monacoTheme = resolvedTheme === "light" ? "light" : "vs-dark";

  if (!mounted) {
    // Loading placeholder during SSR
    return (
      <div
        className={cn(
          "rounded-md border border-fill-3 bg-fill-2 animate-pulse",
          className
        )}
        style={{ height: typeof height === "number" ? `${height}px` : height }}
      />
    );
  }

  return (
    <div className={cn("relative", className)}>
      <div
        className={cn(
          "rounded-md border border-fill-3 overflow-hidden",
          !isValid && "border-destructive",
          disabled && "opacity-50 pointer-events-none"
        )}
      >
        <Editor
          height={height}
          language="json"
          theme={monacoTheme}
          value={stringValue}
          onChange={handleEditorChange}
          onMount={handleEditorMount}
          options={{
            minimap: { enabled: false },
            fontSize,
            ...(lineHeight ? { lineHeight } : {}),
            fontFamily: "JetBrains Mono, monospace",
            lineNumbers: "on",
            scrollBeyondLastLine: false,
            wordWrap: "on",
            automaticLayout: true,
            tabSize: 2,
            formatOnPaste: true,
            formatOnType: true,
            renderLineHighlight: "none",
            overviewRulerBorder: false,
            hideCursorInOverviewRuler: true,
            scrollbar: {
              vertical: "auto",
              horizontal: "hidden",
              verticalScrollbarSize: 8,
            },
            padding: { top: 8, bottom: 8 },
            readOnly: disabled,
            placeholder: placeholder,
          }}
        />
      </div>

      {/* Validation indicator */}
      {showValidation && stringValue && stringValue.trim() !== "" && (
        <div className="absolute top-2 right-2 z-10">
          {isValid ? (
            <div className={cn("flex items-center gap-1 text-xs bg-background/80 px-2 py-1 rounded", statusTextClass.success)}>
              <Check size={14} strokeWidth={1.5} />
              <span>Valid</span>
            </div>
          ) : (
            <div className="flex items-center gap-1 text-xs text-destructive bg-background/80 px-2 py-1 rounded">
              <AlertCircle size={14} strokeWidth={1.5} />
              <span>Invalid</span>
            </div>
          )}
        </div>
      )}

      {/* Error message */}
      {!isValid && error && (
        <p className="text-xs text-destructive mt-1 font-mono truncate">
          {error}
        </p>
      )}
    </div>
  );
}
