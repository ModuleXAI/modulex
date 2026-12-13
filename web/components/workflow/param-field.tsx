'use client';

import { AtSign, Braces } from 'lucide-react';
import * as React from 'react';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { MonacoJsonEditor } from '@/components/ui/monaco-json-editor';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { SegmentedControl } from '@/components/ui/segmented-control';
import { Textarea } from '@/components/ui/textarea';
import { useDebouncedCallback } from '@/hooks/use-debounced-callback';
import {
  ArrayParamEditor,
  isListEditableArray,
} from './array-param-editor';
import {
  type NormalizedParamDef,
  parseNumberInput,
} from '@/lib/workflow/param-schema';
import type { OutputReference } from '@/lib/workflow/reference-utils';
import { cn } from '@/lib/utils';
import { ReferenceField } from './reference-field';

const UNSET = '__unset__';

export interface ParamFieldProps {
  def: NormalizedParamDef;
  value: unknown;
  onChange: (value: unknown) => void;
  outputs: OutputReference[];
  disabled?: boolean;
  /** Known-good example values (transformer catalogs) offered as a dropdown. */
  suggestions?: string[];
  /**
   * Whether `{{ref}}` values mean anything for this param. Function params
   * outside input_mapping are passed RAW by the engine — offering references
   * there would teach a broken pattern.
   */
  allowReferences?: boolean;
}

function isExpressionValue(value: unknown): value is string {
  return typeof value === 'string' && value.includes('{{');
}

/** Legacy boolean values were stored as the strings "true"/"false". */
function asBoolean(value: unknown): boolean | undefined {
  if (value === true || value === 'true') return true;
  if (value === false || value === 'false') return false;
  return undefined;
}

/** Legacy numeric values were stored as strings ("5"). */
function asNumber(value: unknown): number | '' {
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value === 'string' && value.trim() !== '' && !value.includes('{{')) {
    const parsed = Number(value);
    if (Number.isFinite(parsed)) return parsed;
  }
  return '';
}

/** Convert a coercible legacy string into the type's native value. */
function coerceFixedValue(
  type: NormalizedParamDef['type'],
  value: string
): unknown {
  switch (type) {
    case 'boolean':
      return asBoolean(value) ?? value;
    case 'number':
    case 'integer': {
      const parsed = asNumber(value);
      return parsed === '' ? value : parsed;
    }
    case 'object':
    case 'array':
      try {
        return JSON.parse(value);
      } catch {
        return value;
      }
    default:
      return value;
  }
}

/**
 * Whether a committed value can be displayed by this type's fixed editor.
 * Non-coercible strings stay in the expression editor so an in-progress edit
 * (e.g. a half-deleted reference) doesn't swap the control mid-typing.
 */
function isCoercibleFixedValue(
  type: NormalizedParamDef['type'],
  value: unknown
): boolean {
  if (typeof value !== 'string' || value === '') return true;
  if (value.includes('{{')) return false;
  switch (type) {
    case 'boolean':
      return asBoolean(value) !== undefined;
    case 'number':
    case 'integer':
      return asNumber(value) !== '';
    case 'enum':
      return true;
    case 'object':
    case 'array':
      try {
        JSON.parse(value);
        return true;
      } catch {
        return false;
      }
    default:
      return true;
  }
}

function JsonParamEditor({
  value,
  onChange,
  disabled,
}: {
  value: unknown;
  onChange: (value: unknown) => void;
  disabled?: boolean;
}) {
  const [text, setText] = React.useState(() =>
    value === undefined || value === null || value === ''
      ? ''
      : typeof value === 'string'
        ? value
        : JSON.stringify(value, null, 2)
  );
  const lastCommittedRef = React.useRef(value);

  const commit = React.useCallback(
    (next: unknown) => {
      lastCommittedRef.current = next;
      onChange(next);
    },
    [onChange]
  );
  const { debouncedCallback: debouncedCommit, flush } = useDebouncedCallback(
    commit,
    400
  );

  React.useEffect(() => {
    if (value !== lastCommittedRef.current) {
      lastCommittedRef.current = value;
      setText(
        value === undefined || value === null || value === ''
          ? ''
          : typeof value === 'string'
            ? value
            : JSON.stringify(value, null, 2)
      );
    }
  }, [value]);

  const handleChange = React.useCallback(
    (next: string) => {
      setText(next);
      if (next.trim() === '') {
        debouncedCommit('');
        return;
      }
      try {
        debouncedCommit(JSON.parse(next));
      } catch {
        // Keep typing; commit resumes once the JSON parses.
      }
    },
    [debouncedCommit]
  );

  return (
    <div className="rounded-md border overflow-hidden" onBlur={flush}>
      <MonacoJsonEditor
        value={text}
        onChange={handleChange}
        height={110}
        disabled={disabled}
      />
    </div>
  );
}

export interface TypedValueInputProps {
  type: 'string' | 'integer' | 'number' | 'boolean' | 'object' | 'array';
  value: unknown;
  onChange: (value: unknown) => void;
  disabled?: boolean;
  placeholder?: string;
  id?: string;
  'aria-label'?: string;
}

/**
 * Bare typed value editor (no label row, no reference binding) for contexts
 * where the type is user-declared rather than schema-driven — e.g. start-node
 * input parameter defaults.
 */
export function TypedValueInput({
  type,
  value,
  onChange,
  disabled,
  placeholder,
  id,
  'aria-label': ariaLabel,
}: TypedValueInputProps) {
  switch (type) {
    case 'boolean':
      return (
        <Select
          value={value === true ? 'true' : value === false ? 'false' : undefined}
          onValueChange={(next) => onChange(next === 'true')}
          disabled={disabled}
        >
          <SelectTrigger id={id} aria-label={ariaLabel} className="h-8 text-xs">
            <SelectValue placeholder="Select…" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="true" className="text-xs font-mono">
              true
            </SelectItem>
            <SelectItem value="false" className="text-xs font-mono">
              false
            </SelectItem>
          </SelectContent>
        </Select>
      );

    case 'integer':
    case 'number':
      return (
        <Input
          id={id}
          type="number"
          inputMode={type === 'integer' ? 'numeric' : 'decimal'}
          step={type === 'integer' ? 1 : 'any'}
          value={typeof value === 'number' ? value : ''}
          onChange={(event) => onChange(parseNumberInput(event.target.value, type))}
          placeholder={placeholder}
          disabled={disabled}
          aria-label={ariaLabel}
          className="h-8 text-xs font-mono"
        />
      );

    case 'object':
    case 'array':
      return (
        <JsonParamEditor value={value} onChange={onChange} disabled={disabled} />
      );

    default:
      return (
        <Textarea
          id={id}
          value={typeof value === 'string' ? value : String(value ?? '')}
          onChange={(event) => onChange(event.target.value)}
          placeholder={placeholder}
          rows={2}
          disabled={disabled}
          aria-label={ariaLabel}
          className="text-xs font-mono resize-none"
        />
      );
  }
}

function NumberParamInput({
  id,
  type,
  min,
  max,
  required,
  value,
  onChange,
  placeholder,
  disabled,
  ariaLabel,
  onRequestReference,
}: {
  id?: string;
  type: 'number' | 'integer';
  min?: number;
  max?: number;
  required?: boolean;
  value: number | '';
  onChange: (value: unknown) => void;
  placeholder?: string;
  disabled?: boolean;
  ariaLabel?: string;
  onRequestReference?: () => void;
}) {
  const [text, setText] = React.useState(() => (value === '' ? '' : String(value)));
  const lastCommittedRef = React.useRef<number | ''>(value);

  const commit = React.useCallback(
    (next: number | '') => {
      lastCommittedRef.current = next;
      onChange(next);
    },
    [onChange]
  );
  const { debouncedCallback: debouncedCommit, flush } = useDebouncedCallback(
    commit,
    400
  );

  React.useEffect(() => {
    if (value !== lastCommittedRef.current) {
      lastCommittedRef.current = value;
      setText(value === '' ? '' : String(value));
    }
  }, [value]);

  React.useEffect(() => () => flush(), [flush]);

  return (
    <div className="relative">
      <Input
        id={id}
        type="number"
        inputMode={type === 'integer' ? 'numeric' : 'decimal'}
        step={type === 'integer' ? 1 : 'any'}
        min={min}
        max={max}
        required={required || undefined}
        value={text}
        onChange={(event) => {
          setText(event.target.value);
          debouncedCommit(parseNumberInput(event.target.value, type));
        }}
        onBlur={() => flush()}
        placeholder={placeholder}
        disabled={disabled}
        aria-label={ariaLabel}
        className={cn('h-8 text-xs font-mono', onRequestReference && 'pr-7')}
      />
      {onRequestReference && (
        <button
          type="button"
          tabIndex={-1}
          aria-label={`Bind ${ariaLabel ?? 'value'} to a reference`}
          title="Bind to an upstream reference"
          disabled={disabled}
          onClick={onRequestReference}
          className={cn(
            'absolute right-1.5 top-1/2 -translate-y-1/2 flex items-center justify-center w-5 h-5 rounded',
            'text-muted-foreground hover:text-foreground hover:bg-[var(--bg-overlay)]',
            'transition-colors duration-fast disabled:opacity-50 disabled:pointer-events-none'
          )}
        >
          <AtSign size={14} strokeWidth={1.5} aria-hidden="true" />
        </button>
      )}
    </div>
  );
}

function SuggestionField({
  def,
  value,
  onChange,
  outputs,
  disabled,
  suggestions,
}: ParamFieldProps & { suggestions: string[] }) {
  const stringValue = typeof value === 'string' ? value : String(value ?? '');
  const inSuggestions = suggestions.includes(stringValue);
  const [customMode, setCustomMode] = React.useState(
    stringValue !== '' && !inSuggestions
  );

  if (customMode || (stringValue !== '' && !inSuggestions)) {
    return (
      <div className="flex gap-1">
        <div className="flex-1 min-w-0">
          <ReferenceField
            value={stringValue}
            onChange={onChange}
            outputs={outputs}
            disabled={disabled}
            placeholder={def.placeholder ?? def.name}
            aria-label={def.name}
          />
        </div>
        <button
          type="button"
          aria-label={`Use example values for ${def.name}`}
          title="Back to examples"
          className="surface-trigger h-8 px-2 rounded-md text-xs text-muted-foreground shrink-0"
          onClick={() => {
            setCustomMode(false);
            onChange(suggestions[0] ?? '');
          }}
          disabled={disabled}
        >
          <span aria-hidden="true">↩</span>
        </button>
      </div>
    );
  }

  return (
    <Select
      value={stringValue === '' ? undefined : stringValue}
      onValueChange={(next) => {
        if (next === '__custom__') {
          setCustomMode(true);
          onChange('');
        } else {
          onChange(next);
        }
      }}
      disabled={disabled}
    >
      <SelectTrigger aria-label={def.name} className="h-8 text-xs">
        <SelectValue placeholder={def.placeholder ?? 'Select value'} />
      </SelectTrigger>
      <SelectContent>
        {suggestions.map((option) => (
          <SelectItem key={option} value={option} className="text-xs">
            {option}
          </SelectItem>
        ))}
        <SelectItem value="__custom__" className="text-xs text-muted-foreground">
          Custom…
        </SelectItem>
      </SelectContent>
    </Select>
  );
}

/**
 * One node parameter, rendered by its declared type: enums become selects,
 * booleans become explicit true/false choices, numbers get numeric inputs,
 * objects/arrays a JSON editor — each with an escape hatch to bind the whole
 * value to an upstream reference instead (pure `{{ref}}` values keep their
 * native type at run time). String params take references inline.
 */
export function ParamField({
  def,
  value,
  onChange,
  outputs,
  disabled,
  suggestions,
  allowReferences = true,
}: ParamFieldProps) {
  const fieldId = React.useId();
  const expressionCapable =
    allowReferences && def.type !== 'string' && def.type !== 'any';
  const [userMode, setUserMode] = React.useState<
    'auto' | 'fixed' | 'expression'
  >('auto');
  const [arrayView, setArrayView] = React.useState<'list' | 'json'>('list');
  const fixedValueRef = React.useRef<unknown>('');
  const lastModeRef = React.useRef<'fixed' | 'expression'>('fixed');

  const isEmpty = value === '' || value === undefined || value === null;
  const mode: 'fixed' | 'expression' = !expressionCapable
    ? 'fixed'
    : userMode !== 'auto'
      ? userMode
      : isEmpty
        ? // Clearing an expression field mid-edit must not swap the editor
          // out from under the caret.
          lastModeRef.current
        : isExpressionValue(value) || !isCoercibleFixedValue(def.type, value)
          ? 'expression'
          : 'fixed';
  lastModeRef.current = mode;

  // Toggling only switches the editor — nothing is committed until the user
  // actually edits, so merely flipping modes can never unset a stored value.
  const toggleMode = () => {
    if (mode === 'fixed') {
      fixedValueRef.current = value;
      setUserMode('expression');
    } else {
      setUserMode('fixed');
      if (typeof value === 'string' && value !== '') {
        if (!isCoercibleFixedValue(def.type, value)) {
          // The expression editor replaced the value — restore the stash.
          onChange(fixedValueRef.current ?? '');
        } else {
          const coerced = coerceFixedValue(def.type, value);
          if (coerced !== value) onChange(coerced);
        }
      }
    }
  };

  const renderFixedBody = () => {
    if (suggestions && suggestions.length > 0 && def.type !== 'enum') {
      return (
        <SuggestionField
          def={def}
          value={value}
          onChange={onChange}
          outputs={outputs}
          disabled={disabled}
          suggestions={suggestions}
        />
      );
    }

    switch (def.type) {
      case 'enum': {
        const stringValue =
          typeof value === 'string' ? value : String(value ?? '');
        const options = def.enumOptions ?? [];
        const hasCurrent = stringValue === '' || options.includes(stringValue);
        return (
          <Select
            value={stringValue === '' ? undefined : stringValue}
            onValueChange={(next) => onChange(next === UNSET ? '' : next)}
            disabled={disabled}
          >
            <SelectTrigger
              id={fieldId}
              aria-label={def.name}
              aria-required={def.required || undefined}
              className="h-8 text-xs"
            >
              <SelectValue
                placeholder={
                  def.default !== undefined
                    ? `Default (${String(def.default)})`
                    : 'Select value'
                }
              />
            </SelectTrigger>
            <SelectContent>
              {!def.required && (
                <SelectItem value={UNSET} className="text-xs text-muted-foreground">
                  {def.default !== undefined
                    ? `Default (${String(def.default)})`
                    : 'Not set'}
                </SelectItem>
              )}
              {!hasCurrent && (
                <SelectItem value={stringValue} className="text-xs">
                  {stringValue}
                </SelectItem>
              )}
              {options.map((option) => (
                <SelectItem key={option} value={option} className="text-xs">
                  {option}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        );
      }

      case 'boolean': {
        const coerced = asBoolean(value);
        const selectValue =
          coerced === true ? 'true' : coerced === false ? 'false' : undefined;
        return (
          <Select
            value={selectValue}
            onValueChange={(next) =>
              onChange(next === UNSET ? '' : next === 'true')
            }
            disabled={disabled}
          >
            <SelectTrigger
              id={fieldId}
              aria-label={def.name}
              aria-required={def.required || undefined}
              className="h-8 text-xs"
            >
              <SelectValue
                placeholder={
                  def.default !== undefined
                    ? `Default (${String(def.default)})`
                    : 'Select…'
                }
              />
            </SelectTrigger>
            <SelectContent>
              {!def.required && (
                <SelectItem value={UNSET} className="text-xs text-muted-foreground">
                  {def.default !== undefined
                    ? `Default (${String(def.default)})`
                    : 'Not set'}
                </SelectItem>
              )}
              <SelectItem value="true" className="text-xs font-mono">
                true
              </SelectItem>
              <SelectItem value="false" className="text-xs font-mono">
                false
              </SelectItem>
            </SelectContent>
          </Select>
        );
      }

      case 'integer':
      case 'number':
        return (
          <NumberParamInput
            id={fieldId}
            type={def.type}
            min={def.min}
            max={def.max}
            required={def.required}
            value={asNumber(value)}
            onChange={onChange}
            placeholder={
              def.placeholder ??
              (def.default !== undefined ? String(def.default) : '')
            }
            disabled={disabled}
            ariaLabel={def.name}
            onRequestReference={
              expressionCapable
                ? () => {
                    fixedValueRef.current = value;
                    setUserMode('expression');
                  }
                : undefined
            }
          />
        );

      case 'object':
        return (
          <JsonParamEditor value={value} onChange={onChange} disabled={disabled} />
        );

      case 'array': {
        const isEmpty =
          value === '' || value === undefined || value === null;
        let listCapable = isEmpty || isListEditableArray(value);
        if (!listCapable && typeof value === 'string') {
          try {
            listCapable = isListEditableArray(JSON.parse(value));
          } catch {
            listCapable = false;
          }
        }
        const view = listCapable ? arrayView : 'json';

        return (
          <div className="space-y-2">
            {listCapable && (
              <SegmentedControl
                size="sm"
                aria-label={`${def.name} editor mode`}
                value={view}
                onValueChange={(next) => setArrayView(next as 'list' | 'json')}
                options={[
                  { value: 'list', label: 'List' },
                  { value: 'json', label: 'JSON' },
                ]}
              />
            )}
            {view === 'list' ? (
              <ArrayParamEditor
                value={value}
                onChange={onChange}
                outputs={outputs}
                disabled={disabled}
                itemsType={def.itemsType}
                allowReferences={allowReferences}
                name={def.name}
              />
            ) : (
              <JsonParamEditor
                value={value}
                onChange={onChange}
                disabled={disabled}
              />
            )}
          </div>
        );
      }

      default: {
        if (!allowReferences) {
          return (
            <TypedValueInput
              id={fieldId}
              type="string"
              value={typeof value === 'string' ? value : String(value ?? '')}
              onChange={onChange}
              placeholder={def.placeholder ?? `Enter ${def.name}…`}
              disabled={disabled}
              aria-label={def.name}
            />
          );
        }
        return (
          <ReferenceField
            value={typeof value === 'string' ? value : String(value ?? '')}
            onChange={onChange}
            outputs={outputs}
            disabled={disabled}
            multiline={def.multiline}
            rows={2}
            required={def.required}
            warnMultiReference
            placeholder={def.placeholder ?? `Enter ${def.name}…`}
            aria-label={def.name}
            id={fieldId}
          />
        );
      }
    }
  };

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-1.5 min-w-0">
        <Label
          htmlFor={
            def.type === 'object' || def.type === 'array' ? undefined : fieldId
          }
          className="text-xs font-mono text-muted-foreground truncate"
          title={def.name}
        >
          {def.name}
          {def.required && (
            <span className="text-destructive ml-0.5" aria-hidden="true">
              *
            </span>
          )}
        </Label>
        <Badge
          variant="secondary"
          className="text-xs px-1 py-0 h-3.5 font-mono font-medium shrink-0"
        >
          {def.type}
        </Badge>
        <div className="flex-1" />
        {expressionCapable && (
          <button
            type="button"
            aria-pressed={mode === 'expression'}
            aria-label={`Bind ${def.name} to a reference`}
            title={
              mode === 'expression'
                ? 'Switch back to a fixed value'
                : 'Bind to an upstream reference'
            }
            onClick={toggleMode}
            disabled={disabled}
            className={cn(
              'flex items-center justify-center w-5 h-5 rounded transition-colors duration-fast shrink-0',
              'disabled:opacity-50 disabled:pointer-events-none',
              mode === 'expression'
                ? 'text-primary bg-primary/10'
                : 'text-muted-foreground hover:text-foreground hover:bg-[var(--bg-overlay)] focus-visible:text-foreground focus-visible:bg-[var(--bg-overlay)]'
            )}
          >
            <Braces size={14} strokeWidth={1.5} aria-hidden="true" />
          </button>
        )}
      </div>

      {mode === 'expression' ? (
        <ReferenceField
          value={typeof value === 'string' ? value : ''}
          onChange={onChange}
          outputs={outputs}
          disabled={disabled}
          warnMultiReference
          // Templates stringify at run time — every type except enum needs
          // its native value, so the binding must be one pure reference.
          singleReference={def.type !== 'enum'}
          autoFocus={userMode === 'expression'}
          placeholder="{{nodeId.field}}"
          aria-label={`${def.name} reference`}
          id={fieldId}
        />
      ) : (
        renderFixedBody()
      )}

      {def.description && (
        <p className="text-xs text-muted-foreground">{def.description}</p>
      )}
    </div>
  );
}
