"use client";

import { memo, useState, useCallback } from "react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Plus, X } from "lucide-react";
import { cn } from "@/lib/utils";

export interface TagsInputProps {
  value?: string[];
  onChange: (value: string[]) => void;
  placeholder?: string;
  disabled?: boolean;
  className?: string;
}

function TagsInputComponent({
  value = [],
  onChange,
  placeholder = "Add tag…",
  disabled = false,
  className,
}: TagsInputProps) {
  const [inputValue, setInputValue] = useState("");

  const handleAddTag = useCallback(() => {
    if (disabled) return;
    const trimmed = inputValue.trim();
    if (trimmed && !value.includes(trimmed)) {
      onChange([...value, trimmed]);
      setInputValue("");
    }
  }, [disabled, inputValue, value, onChange]);

  const handleRemoveTag = useCallback(
    (tagToRemove: string) => {
      if (disabled) return;
      onChange(value.filter((tag) => tag !== tagToRemove));
    },
    [disabled, value, onChange]
  );

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      if (e.key === "Enter") {
        e.preventDefault();
        handleAddTag();
      }
    },
    [handleAddTag]
  );

  return (
    <div className={cn("space-y-2", className)}>
      <div className="flex gap-2">
        <Input
          value={inputValue}
          autoComplete="off"
          spellCheck={false}
          aria-label="New tag"
          onChange={(e) => setInputValue(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={placeholder}
          className="flex-1 h-8 text-xs font-mono"
          disabled={disabled}
        />
        <Button
          type="button"
          size="sm"
          variant="secondary"
          aria-label="Add tag"
          onClick={handleAddTag}
          disabled={disabled || !inputValue.trim()}
          className="h-8 w-8 p-0"
        >
          <Plus size={14} strokeWidth={2} aria-hidden="true" />
        </Button>
      </div>

      {value.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {value.map((tag) => (
            <Badge
              key={tag}
              variant="secondary"
              className="gap-1 text-2xs font-mono px-2 py-0.5 h-5"
            >
              <span className="truncate max-w-[120px]">{tag}</span>
              <button
                type="button"
                onClick={() => handleRemoveTag(tag)}
                aria-label={`Remove tag ${tag}`}
                className="hover:text-destructive focus-visible:text-destructive transition-colors ml-0.5 rounded"
                disabled={disabled}
              >
                <X size={14} strokeWidth={1.5} aria-hidden="true" />
              </button>
            </Badge>
          ))}
        </div>
      )}
    </div>
  );
}

export const TagsInput = memo(TagsInputComponent);
