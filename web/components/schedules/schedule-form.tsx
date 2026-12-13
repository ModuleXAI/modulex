'use client'

import { useState, useEffect, useCallback } from 'react'
import { Loader2, AlertCircle } from 'lucide-react'
import { toast } from 'sonner'
import cronstrue from 'cronstrue'
import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { schedulesAPI } from '@/lib/api/schedules'
import { TimezoneSelector } from './timezone-selector'
import type { Schedule, ScheduleType, CreateScheduleRequest, UpdateScheduleRequest } from '@/types/schedules'

interface ScheduleFormProps {
  workflowId: string
  schedule?: Schedule  // For edit mode
  onSuccess?: (schedule: Schedule) => void
  onCancel?: () => void
  disabled?: boolean
  showFooter?: boolean
  onSubmitRef?: (submitFn: () => void) => void
  onSubmittingChange?: (submitting: boolean) => void
}

// Frequency types for the UI
type FrequencyType = 'minutes' | 'hours' | 'daily' | 'weekly' | 'custom'

// Days of week
const DAYS_OF_WEEK = [
  { value: '1', label: 'Monday' },
  { value: '2', label: 'Tuesday' },
  { value: '3', label: 'Wednesday' },
  { value: '4', label: 'Thursday' },
  { value: '5', label: 'Friday' },
  { value: '6', label: 'Saturday' },
  { value: '0', label: 'Sunday' },
]

function getBrowserTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone
  } catch {
    return 'UTC'
  }
}

function getCronDescription(cron: string): string {
  try {
    return cronstrue.toString(cron, { use24HourTimeFormat: true })
  } catch {
    return 'Invalid expression'
  }
}

// Parse existing schedule to determine frequency type
function parseScheduleToFrequency(schedule: Schedule): {
  frequencyType: FrequencyType
  minuteValue: number
  hourValue: number
  dailyHour: string
  dailyMinute: string
  weeklyDay: string
  weeklyHour: string
  weeklyMinute: string
  customCron: string
} {
  const defaults = {
    frequencyType: 'daily' as FrequencyType,
    minuteValue: 5,
    hourValue: 1,
    dailyHour: '09',
    dailyMinute: '00',
    weeklyDay: '1',
    weeklyHour: '09',
    weeklyMinute: '00',
    customCron: '0 9 * * *',
  }

  if (schedule.schedule_type === 'interval' && schedule.interval_seconds) {
    const seconds = schedule.interval_seconds
    if (seconds < 3600) {
      // Less than an hour - it's minutes
      return { ...defaults, frequencyType: 'minutes', minuteValue: Math.floor(seconds / 60) }
    } else {
      // Hours
      return { ...defaults, frequencyType: 'hours', hourValue: Math.floor(seconds / 3600) }
    }
  }

  if (schedule.schedule_type === 'cron' && schedule.cron_expression) {
    const parts = schedule.cron_expression.trim().split(/\s+/)
    if (parts.length === 5) {
      const [minute, hour, dayOfMonth, month, dayOfWeek] = parts

      // Check if it's a simple daily pattern: "X Y * * *"
      if (dayOfMonth === '*' && month === '*' && dayOfWeek === '*' && !hour.includes('*') && !minute.includes('/')) {
        return {
          ...defaults,
          frequencyType: 'daily',
          dailyHour: hour.padStart(2, '0'),
          dailyMinute: minute.padStart(2, '0'),
        }
      }

      // Check if it's a weekly pattern: "X Y * * Z"
      if (dayOfMonth === '*' && month === '*' && dayOfWeek !== '*' && !hour.includes('*')) {
        return {
          ...defaults,
          frequencyType: 'weekly',
          weeklyDay: dayOfWeek,
          weeklyHour: hour.padStart(2, '0'),
          weeklyMinute: minute.padStart(2, '0'),
        }
      }

      // Otherwise it's custom
      return { ...defaults, frequencyType: 'custom', customCron: schedule.cron_expression }
    }
  }

  return defaults
}

export function ScheduleForm({
  workflowId,
  schedule,
  onSuccess,
  onCancel,
  disabled = false,
  showFooter = true,
  onSubmitRef,
  onSubmittingChange,
}: ScheduleFormProps) {
  const isEditMode = !!schedule

  // Form state
  const [name, setName] = useState(schedule?.name || '')
  const [timezone, setTimezone] = useState(schedule?.timezone || getBrowserTimezone())

  // Frequency state
  const [frequencyType, setFrequencyType] = useState<FrequencyType>('daily')
  const [minuteValue, setMinuteValue] = useState(5)
  const [hourValue, setHourValue] = useState(1)
  const [dailyHour, setDailyHour] = useState('09')
  const [dailyMinute, setDailyMinute] = useState('00')
  const [weeklyDay, setWeeklyDay] = useState('1')
  const [weeklyHour, setWeeklyHour] = useState('09')
  const [weeklyMinute, setWeeklyMinute] = useState('00')
  const [customCron, setCustomCron] = useState('0 9 * * *')

  // UI state
  const [submitting, setSubmitting] = useState(false)
  const [errors, setErrors] = useState<Record<string, string>>({})

  // Notify parent of submitting state changes
  useEffect(() => {
    onSubmittingChange?.(submitting)
  }, [submitting, onSubmittingChange])

  // Update form when schedule changes (edit mode)
  useEffect(() => {
    if (schedule) {
      setName(schedule.name)
      setTimezone(schedule.timezone)

      const parsed = parseScheduleToFrequency(schedule)
      setFrequencyType(parsed.frequencyType)
      setMinuteValue(parsed.minuteValue)
      setHourValue(parsed.hourValue)
      setDailyHour(parsed.dailyHour)
      setDailyMinute(parsed.dailyMinute)
      setWeeklyDay(parsed.weeklyDay)
      setWeeklyHour(parsed.weeklyHour)
      setWeeklyMinute(parsed.weeklyMinute)
      setCustomCron(parsed.customCron)
    }
  }, [schedule])

  // Calculate the schedule type and value based on frequency selection
  const getScheduleData = useCallback((): { type: ScheduleType; interval?: number; cron?: string } => {
    switch (frequencyType) {
      case 'minutes':
        return { type: 'interval', interval: minuteValue * 60 }
      case 'hours':
        return { type: 'interval', interval: hourValue * 3600 }
      case 'daily':
        return { type: 'cron', cron: `${dailyMinute} ${dailyHour} * * *` }
      case 'weekly':
        return { type: 'cron', cron: `${weeklyMinute} ${weeklyHour} * * ${weeklyDay}` }
      case 'custom':
        return { type: 'cron', cron: customCron }
      default:
        return { type: 'cron', cron: '0 9 * * *' }
    }
  }, [frequencyType, minuteValue, hourValue, dailyHour, dailyMinute, weeklyDay, weeklyHour, weeklyMinute, customCron])

  // Get human-readable description
  const getDescription = useCallback((): string => {
    const data = getScheduleData()
    if (data.type === 'interval' && data.interval) {
      if (data.interval < 3600) {
        const mins = data.interval / 60
        return `Runs every ${mins} minute${mins > 1 ? 's' : ''}`
      } else {
        const hours = data.interval / 3600
        return `Runs every ${hours} hour${hours > 1 ? 's' : ''}`
      }
    }
    if (data.type === 'cron' && data.cron) {
      return getCronDescription(data.cron)
    }
    return ''
  }, [getScheduleData])

  // Validation
  const validate = useCallback((): boolean => {
    const newErrors: Record<string, string> = {}

    if (!name.trim()) {
      newErrors.name = 'Name is required'
    } else if (name.length > 255) {
      newErrors.name = 'Max 255 characters'
    }

    if (frequencyType === 'minutes') {
      if (minuteValue < 1 || minuteValue > 59) {
        newErrors.schedule = 'Minutes must be 1-59'
      }
    } else if (frequencyType === 'hours') {
      if (hourValue < 1 || hourValue > 23) {
        newErrors.schedule = 'Hours must be 1-23'
      }
    } else if (frequencyType === 'custom') {
      if (!customCron.trim()) {
        newErrors.schedule = 'Cron expression required'
      } else {
        const parts = customCron.trim().split(/\s+/)
        if (parts.length !== 5) {
          newErrors.schedule = 'Invalid cron (need 5 parts)'
        }
      }
    }

    setErrors(newErrors)
    return Object.keys(newErrors).length === 0
  }, [name, frequencyType, minuteValue, hourValue, customCron])

  // Submit handler
  const handleSubmit = useCallback(async () => {
    if (!validate()) return

    setSubmitting(true)

    try {
      const scheduleData = getScheduleData()

      if (isEditMode && schedule) {
        const updateData: UpdateScheduleRequest = {
          name: name.trim(),
          schedule_type: scheduleData.type,
          interval_seconds: scheduleData.interval,
          cron_expression: scheduleData.cron,
          timezone,
        }
        const updated = await schedulesAPI.update(schedule.id, updateData)
        toast.success('Schedule updated')
        onSuccess?.(updated)
      } else {
        const createData: CreateScheduleRequest = {
          workflow_id: workflowId,
          name: name.trim(),
          schedule_type: scheduleData.type,
          interval_seconds: scheduleData.interval,
          cron_expression: scheduleData.cron,
          timezone,
        }
        const created = await schedulesAPI.create(createData)
        toast.success('Schedule created')
        onSuccess?.(created)
      }
    } catch (error: any) {
      toast.error(isEditMode ? 'Failed to update' : 'Failed to create', {
        description: error?.message,
      })
    } finally {
      setSubmitting(false)
    }
  }, [validate, getScheduleData, isEditMode, schedule, workflowId, name, timezone, onSuccess])

  // Expose submit function to parent
  useEffect(() => {
    onSubmitRef?.(handleSubmit)
  }, [handleSubmit, onSubmitRef])

  const isDisabled = disabled || submitting

  // Generate hour options (00-23)
  const hourOptions = Array.from({ length: 24 }, (_, i) => i.toString().padStart(2, '0'))
  // Generate minute options (00-59)
  const minuteOptions = Array.from({ length: 60 }, (_, i) => i.toString().padStart(2, '0'))

  return (
    <div className="flex flex-col h-full">
      <div className="flex-1 p-4 space-y-4">
        {/* Name */}
        <div className="space-y-1.5">
          <Label htmlFor="name" className="text-xs">
            Name <span className="text-destructive">*</span>
          </Label>
          <Input
            id="name"
            name="scheduleName"
            autoComplete="off"
            spellCheck={false}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Daily Report"
            disabled={isDisabled}
            aria-invalid={!!errors.name}
            aria-describedby={errors.name ? 'schedule-name-error' : undefined}
            className={cn(
              'h-8 text-xs',
              errors.name && 'border-destructive'
            )}
          />
          {errors.name && (
            <p id="schedule-name-error" role="alert" className="text-xs text-destructive">{errors.name}</p>
          )}
        </div>

        {/* Frequency Type */}
        <div className="space-y-1.5">
          <Label htmlFor="schedule-frequency" className="text-xs">Frequency</Label>
          <Select value={frequencyType} onValueChange={(v) => setFrequencyType(v as FrequencyType)} disabled={isDisabled}>
            <SelectTrigger id="schedule-frequency" className="h-8 text-xs">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="minutes" className="text-xs">Every X minutes</SelectItem>
              <SelectItem value="hours" className="text-xs">Every X hours</SelectItem>
              <SelectItem value="daily" className="text-xs">Daily at</SelectItem>
              <SelectItem value="weekly" className="text-xs">Weekly on</SelectItem>
              <SelectItem value="custom" className="text-xs">Custom (Cron)</SelectItem>
            </SelectContent>
          </Select>
        </div>

        {/* Dynamic inputs based on frequency type */}
        {frequencyType === 'minutes' && (
          <div className="space-y-1.5">
            <Label htmlFor="schedule-every-minutes" className="text-xs">Every</Label>
            <div className="flex items-center gap-2">
              <Input
                id="schedule-every-minutes"
                type="number"
                inputMode="numeric"
                min={1}
                max={59}
                value={minuteValue}
                onChange={(e) => setMinuteValue(Math.max(1, Math.min(59, parseInt(e.target.value) || 1)))}
                disabled={isDisabled}
                className="h-8 w-20 text-xs"
              />
              <span className="text-xs text-muted-foreground">minute(s)</span>
            </div>
          </div>
        )}

        {frequencyType === 'hours' && (
          <div className="space-y-1.5">
            <Label htmlFor="schedule-every-hours" className="text-xs">Every</Label>
            <div className="flex items-center gap-2">
              <Input
                id="schedule-every-hours"
                type="number"
                inputMode="numeric"
                min={1}
                max={23}
                value={hourValue}
                onChange={(e) => setHourValue(Math.max(1, Math.min(23, parseInt(e.target.value) || 1)))}
                disabled={isDisabled}
                className="h-8 w-20 text-xs"
              />
              <span className="text-xs text-muted-foreground">hour(s)</span>
            </div>
          </div>
        )}

        {frequencyType === 'daily' && (
          <div className="space-y-1.5">
            <Label className="text-xs">Time</Label>
            <div className="flex items-center gap-1">
              <Select value={dailyHour} onValueChange={setDailyHour} disabled={isDisabled}>
                <SelectTrigger aria-label="Hour" className="h-8 w-[70px] text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent className="max-h-[200px]">
                  {hourOptions.map((h) => (
                    <SelectItem key={h} value={h} className="text-xs">{h}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <span className="text-xs text-muted-foreground">:</span>
              <Select value={dailyMinute} onValueChange={setDailyMinute} disabled={isDisabled}>
                <SelectTrigger aria-label="Minute" className="h-8 w-[70px] text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent className="max-h-[200px]">
                  {minuteOptions.map((m) => (
                    <SelectItem key={m} value={m} className="text-xs">{m}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>
        )}

        {frequencyType === 'weekly' && (
          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="schedule-weekly-day" className="text-xs">Day</Label>
              <Select value={weeklyDay} onValueChange={setWeeklyDay} disabled={isDisabled}>
                <SelectTrigger id="schedule-weekly-day" className="h-8 text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {DAYS_OF_WEEK.map((day) => (
                    <SelectItem key={day.value} value={day.value} className="text-xs">
                      {day.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label className="text-xs">Time</Label>
              <div className="flex items-center gap-1">
                <Select value={weeklyHour} onValueChange={setWeeklyHour} disabled={isDisabled}>
                  <SelectTrigger aria-label="Hour" className="h-8 w-[70px] text-xs">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent className="max-h-[200px]">
                    {hourOptions.map((h) => (
                      <SelectItem key={h} value={h} className="text-xs">{h}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <span className="text-xs text-muted-foreground">:</span>
                <Select value={weeklyMinute} onValueChange={setWeeklyMinute} disabled={isDisabled}>
                  <SelectTrigger aria-label="Minute" className="h-8 w-[70px] text-xs">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent className="max-h-[200px]">
                    {minuteOptions.map((m) => (
                      <SelectItem key={m} value={m} className="text-xs">{m}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>
          </div>
        )}

        {frequencyType === 'custom' && (
          <div className="space-y-1.5">
            <Label htmlFor="schedule-cron-expression" className="text-xs">Cron expression</Label>
            <Input
              id="schedule-cron-expression"
              aria-invalid={!!errors.schedule}
              value={customCron}
              onChange={(e) => setCustomCron(e.target.value)}
              placeholder="0 9 * * *"
              disabled={isDisabled}
              className={cn(
                'h-8 text-xs font-mono',
                errors.schedule && 'border-destructive'
              )}
            />
            <p className="text-xs text-muted-foreground">
              Format: minute hour day month weekday
            </p>
          </div>
        )}

        {errors.schedule && (
          <p className="text-xs text-destructive flex items-center gap-1">
            <AlertCircle size={14} strokeWidth={1.5} aria-hidden="true" />
            {errors.schedule}
          </p>
        )}

        {/* Schedule Preview */}
        <div className="p-2.5 rounded-md bg-fill-3 border border-fill-2" role="status" aria-live="polite">
          <p className="text-xs text-muted-foreground">
            {getDescription()}
          </p>
        </div>

        {/* Timezone - only show for time-based schedules */}
        {(frequencyType === 'daily' || frequencyType === 'weekly' || frequencyType === 'custom') && (
          <div className="space-y-1.5">
            <Label className="text-xs">Timezone</Label>
            <TimezoneSelector
              value={timezone}
              onChange={setTimezone}
              disabled={isDisabled}
            />
          </div>
        )}
      </div>

      {/* Footer - only show if showFooter is true */}
      {showFooter && (
        <div className="border-t border-fill-2 px-4 py-3 flex justify-end gap-2 shrink-0">
          {onCancel && (
            <Button
              variant="ghost"
              size="sm"
              onClick={onCancel}
              disabled={submitting}
              className="h-8 px-4 text-xs"
            >
              Cancel
            </Button>
          )}
          <Button
            size="sm"
            onClick={handleSubmit}
            disabled={isDisabled}
            className="h-8 px-4 text-xs gap-1.5"
          >
            {submitting && <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" />}
            {isEditMode ? 'Update' : 'Create'}
          </Button>
        </div>
      )}
    </div>
  )
}
