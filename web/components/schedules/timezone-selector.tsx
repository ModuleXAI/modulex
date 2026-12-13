'use client'

import { useState, useMemo, useCallback } from 'react'
import { Check, ChevronsUpDown, Globe } from 'lucide-react'
import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command'
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover'

interface TimezoneOption {
  value: string
  label: string
  offset: string
}

interface TimezoneSelectorProps {
  value: string
  onChange: (timezone: string) => void
  disabled?: boolean
  className?: string
}

// Static timezone data
const TIMEZONE_DATA: Record<string, TimezoneOption[]> = {
  UTC: [
    { value: 'UTC', label: 'UTC (Coordinated Universal Time)', offset: '+00:00' },
  ],
  Europe: [
    { value: 'Europe/Istanbul', label: 'Istanbul (Turkey)', offset: '+03:00' },
    { value: 'Europe/London', label: 'London (UK)', offset: '+00:00' },
    { value: 'Europe/Paris', label: 'Paris (France)', offset: '+01:00' },
    { value: 'Europe/Berlin', label: 'Berlin (Germany)', offset: '+01:00' },
    { value: 'Europe/Moscow', label: 'Moscow (Russia)', offset: '+03:00' },
    { value: 'Europe/Amsterdam', label: 'Amsterdam (Netherlands)', offset: '+01:00' },
  ],
  America: [
    { value: 'America/New_York', label: 'New York (EST/EDT)', offset: '-05:00' },
    { value: 'America/Los_Angeles', label: 'Los Angeles (PST/PDT)', offset: '-08:00' },
    { value: 'America/Chicago', label: 'Chicago (CST/CDT)', offset: '-06:00' },
    { value: 'America/Denver', label: 'Denver (MST/MDT)', offset: '-07:00' },
    { value: 'America/Toronto', label: 'Toronto (Canada)', offset: '-05:00' },
    { value: 'America/Sao_Paulo', label: 'São Paulo (Brazil)', offset: '-03:00' },
  ],
  Asia: [
    { value: 'Asia/Tokyo', label: 'Tokyo (Japan)', offset: '+09:00' },
    { value: 'Asia/Shanghai', label: 'Shanghai (China)', offset: '+08:00' },
    { value: 'Asia/Singapore', label: 'Singapore', offset: '+08:00' },
    { value: 'Asia/Dubai', label: 'Dubai (UAE)', offset: '+04:00' },
    { value: 'Asia/Seoul', label: 'Seoul (South Korea)', offset: '+09:00' },
    { value: 'Asia/Hong_Kong', label: 'Hong Kong', offset: '+08:00' },
    { value: 'Asia/Kolkata', label: 'Mumbai/Kolkata (India)', offset: '+05:30' },
  ],
  Pacific: [
    { value: 'Pacific/Auckland', label: 'Auckland (New Zealand)', offset: '+12:00' },
    { value: 'Australia/Sydney', label: 'Sydney (Australia)', offset: '+10:00' },
    { value: 'Australia/Melbourne', label: 'Melbourne (Australia)', offset: '+10:00' },
  ],
  Africa: [
    { value: 'Africa/Cairo', label: 'Cairo (Egypt)', offset: '+02:00' },
    { value: 'Africa/Johannesburg', label: 'Johannesburg (South Africa)', offset: '+02:00' },
  ],
}

// Region order for display
const REGION_ORDER = ['UTC', 'Europe', 'America', 'Asia', 'Pacific', 'Africa']

// Region display names
const REGION_LABELS: Record<string, string> = {
  UTC: 'UTC',
  Europe: 'Europe',
  America: 'Americas',
  Asia: 'Asia',
  Pacific: 'Pacific / Australia',
  Africa: 'Africa',
}

// Flatten all timezones for search
const ALL_TIMEZONES = Object.values(TIMEZONE_DATA).flat()

export function TimezoneSelector({
  value,
  onChange,
  disabled = false,
  className,
}: TimezoneSelectorProps) {
  const [open, setOpen] = useState(false)
  const [searchQuery, setSearchQuery] = useState('')

  // Filter timezones based on search query
  const filteredTimezones = useMemo(() => {
    if (!searchQuery) return null

    const query = searchQuery.toLowerCase()
    return ALL_TIMEZONES.filter(
      (tz) =>
        tz.label.toLowerCase().includes(query) ||
        tz.value.toLowerCase().includes(query) ||
        tz.offset.includes(query)
    )
  }, [searchQuery])

  // Find current selected timezone option
  const selectedOption = useMemo(() => {
    if (!value) return null
    return ALL_TIMEZONES.find((tz) => tz.value === value) || {
      value,
      label: value.split('/').pop()?.replace(/_/g, ' ') || value,
      offset: '',
    }
  }, [value])

  // Handle timezone selection
  const handleSelect = useCallback((timezoneValue: string) => {
    onChange(timezoneValue)
    setOpen(false)
    setSearchQuery('')
  }, [onChange])

  // Get browser timezone for default
  const browserTimezone = useMemo(() => {
    try {
      return Intl.DateTimeFormat().resolvedOptions().timeZone
    } catch {
      return 'UTC'
    }
  }, [])

  const displayValue = selectedOption
    ? `${selectedOption.label}${selectedOption.offset ? ` (${selectedOption.offset})` : ''}`
    : value || 'Select timezone…'

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          variant="outline"
          role="combobox"
          aria-expanded={open}
          disabled={disabled}
          className={cn(
            'w-full justify-between text-xs h-9',
            !value && 'text-muted-foreground',
            className
          )}
        >
          <div className="flex items-center gap-2 truncate">
            <Globe size={14} strokeWidth={1.5} className="shrink-0 text-muted-foreground" aria-hidden="true" />
            <span className="truncate">{displayValue}</span>
          </div>
          <ChevronsUpDown size={12} strokeWidth={1.5} className="ml-2 shrink-0 opacity-50" aria-hidden="true" />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-[min(380px,calc(100vw-2rem))] p-0" align="start">
        <Command shouldFilter={false} className="overflow-visible">
          <CommandInput
            placeholder="Search timezone…"
            value={searchQuery}
            onValueChange={setSearchQuery}
            className="h-9 text-xs"
          />
          <CommandList className="max-h-[280px]! overflow-auto!">
              {/* Search Results */}
              {filteredTimezones && filteredTimezones.length > 0 && (
                <CommandGroup heading="Search Results">
                  {filteredTimezones.map((tz) => (
                    <CommandItem
                      key={tz.value}
                      value={tz.value}
                      onSelect={handleSelect}
                      className="text-xs"
                    >
                      <Check
                        size={14}
                        strokeWidth={1.5}
                        className={cn(
                          'mr-2',
                          value === tz.value ? 'opacity-100' : 'opacity-0'
                        )}
                      />
                      <span className="flex-1 truncate">{tz.label}</span>
                      <span className="ml-2 text-muted-foreground shrink-0">
                        {tz.offset}
                      </span>
                    </CommandItem>
                  ))}
                </CommandGroup>
              )}

              {/* No results */}
              {filteredTimezones && filteredTimezones.length === 0 && (
                <CommandEmpty className="py-6 text-center text-xs text-muted-foreground">
                  No timezone found.
                </CommandEmpty>
              )}

              {/* Show all timezones when not searching */}
              {!filteredTimezones && (
                <>
                  {/* Browser timezone suggestion */}
                  {browserTimezone && browserTimezone !== value && (
                    <CommandGroup heading="Detected">
                      <CommandItem
                        value={browserTimezone}
                        onSelect={handleSelect}
                        className="text-xs"
                      >
                        <Check
                          size={14}
                          strokeWidth={1.5}
                          className={cn(
                            'mr-2',
                            value === browserTimezone ? 'opacity-100' : 'opacity-0'
                          )}
                        />
                        <span className="flex-1 truncate">
                          {browserTimezone.split('/').pop()?.replace(/_/g, ' ')}
                        </span>
                        <span className="ml-2 text-muted-foreground text-xs">
                          Your timezone
                        </span>
                      </CommandItem>
                    </CommandGroup>
                  )}

                  {/* Timezones by region */}
                  {REGION_ORDER.map((region) => {
                    const regionTimezones = TIMEZONE_DATA[region]
                    if (!regionTimezones || regionTimezones.length === 0) return null

                    return (
                      <CommandGroup key={region} heading={REGION_LABELS[region] || region}>
                        {regionTimezones.map((tz) => (
                          <CommandItem
                            key={tz.value}
                            value={tz.value}
                            onSelect={handleSelect}
                            className="text-xs"
                          >
                            <Check
                              className={cn(
                                'mr-2 h-3.5 w-3.5',
                                value === tz.value ? 'opacity-100' : 'opacity-0'
                              )}
                            />
                            <span className="flex-1 truncate">{tz.label}</span>
                            <span className="ml-2 text-muted-foreground shrink-0">
                              {tz.offset}
                            </span>
                          </CommandItem>
                        ))}
                      </CommandGroup>
                    )
                  })}
                </>
              )}
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  )
}
