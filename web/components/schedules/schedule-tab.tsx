'use client'

import { useState, useEffect, useCallback, useRef, useImperativeHandle, forwardRef } from 'react'
import { motion, AnimatePresence } from 'motion/react'
import { Clock, AlertTriangle, Loader2 } from 'lucide-react'
import { toast } from 'sonner'
import { ScrollArea } from '@/components/ui/scroll-area'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { schedulesAPI } from '@/lib/api/schedules'
import { track } from '@/lib/analytics'
import { ScheduleList } from './schedule-list'
import { ScheduleForm } from './schedule-form'
import { ScheduleRunList } from './schedule-run-list'
import type { Schedule } from '@/types/schedules'

export type ScheduleView = 'list' | 'create' | 'edit' | 'history'

export interface ScheduleTabRef {
  view: ScheduleView
  handleCreate: () => void
  handleBack: () => void
  handleSubmit: () => void
  isSubmitting: boolean
}

interface ScheduleTabProps {
  workflowId: string
  workflowName: string
  hasLiveDeployment: boolean
  canEdit?: boolean
  onViewChange?: (view: ScheduleView) => void
  onSubmittingChange?: (submitting: boolean) => void
}

export const ScheduleTab = forwardRef<ScheduleTabRef, ScheduleTabProps>(({
  workflowId,
  workflowName,
  hasLiveDeployment,
  canEdit = false,
  onViewChange,
  onSubmittingChange,
}, ref) => {
  // State
  const [schedules, setSchedules] = useState<Schedule[]>([])
  const [loading, setLoading] = useState(true)
  const [view, setView] = useState<ScheduleView>('list')
  const [selectedSchedule, setSelectedSchedule] = useState<Schedule | null>(null)
  const [actionLoading, setActionLoading] = useState<string | null>(null)
  const [deleteConfirmSchedule, setDeleteConfirmSchedule] = useState<Schedule | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)

  const fetchingRef = useRef(false)
  const formSubmitRef = useRef<(() => void) | null>(null)
  const viewRef = useRef(view)
  useEffect(() => { viewRef.current = view }, [view])

  // Notify parent of view changes
  useEffect(() => {
    onViewChange?.(view)
  }, [view, onViewChange])

  // Notify parent of submitting state changes
  useEffect(() => {
    onSubmittingChange?.(isSubmitting)
  }, [isSubmitting, onSubmittingChange])

  // Expose methods to parent via ref
  useImperativeHandle(ref, () => ({
    view,
    handleCreate: () => {
      setSelectedSchedule(null)
      setView('create')
    },
    handleBack: () => {
      setView('list')
      setSelectedSchedule(null)
    },
    handleSubmit: () => {
      formSubmitRef.current?.()
    },
    isSubmitting,
  }), [view, isSubmitting])

  // Fetch schedules
  const fetchSchedules = useCallback(async () => {
    if (fetchingRef.current) return
    fetchingRef.current = true
    setLoading(true)

    try {
      const response = await schedulesAPI.list({ workflow_id: workflowId, limit: 50 })
      setSchedules(response.schedules)
    } catch (error: any) {
      toast.error('Failed to load schedules', { description: error?.message })
    } finally {
      setLoading(false)
      fetchingRef.current = false
    }
  }, [workflowId])

  useEffect(() => {
    fetchSchedules()
  }, [fetchSchedules])

  // Handlers
  const handleEdit = useCallback((schedule: Schedule) => {
    setSelectedSchedule(schedule)
    setView('edit')
  }, [])

  const handleViewHistory = useCallback((schedule: Schedule) => {
    setSelectedSchedule(schedule)
    setView('history')
  }, [])

  const handleBack = useCallback(() => {
    setView('list')
    setSelectedSchedule(null)
  }, [])

  const handleFormSuccess = useCallback((schedule: Schedule) => {
    if (viewRef.current === 'create') {
      track('workflow_schedule_created', { workflow_id: workflowId, schedule_id: schedule.id })
    }
    fetchSchedules()
    setView('list')
    setSelectedSchedule(null)
  }, [fetchSchedules, workflowId])

  const handlePause = useCallback(async (schedule: Schedule) => {
    setActionLoading(schedule.id)
    try {
      await schedulesAPI.pause(schedule.id)
      toast.success('Schedule paused')
      fetchSchedules()
    } catch (error: any) {
      toast.error('Failed to pause schedule', { description: error?.message })
    } finally {
      setActionLoading(null)
    }
  }, [fetchSchedules])

  const handleResume = useCallback(async (schedule: Schedule) => {
    setActionLoading(schedule.id)
    try {
      await schedulesAPI.resume(schedule.id)
      toast.success('Schedule resumed')
      fetchSchedules()
    } catch (error: any) {
      toast.error('Failed to resume schedule', { description: error?.message })
    } finally {
      setActionLoading(null)
    }
  }, [fetchSchedules])

  const handleDeleteConfirm = useCallback((schedule: Schedule) => {
    setDeleteConfirmSchedule(schedule)
  }, [])

  const handleDelete = useCallback(async () => {
    if (!deleteConfirmSchedule) return

    setActionLoading(deleteConfirmSchedule.id)
    try {
      await schedulesAPI.delete(deleteConfirmSchedule.id)
      toast.success('Schedule deleted')
      fetchSchedules()
    } catch (error: any) {
      toast.error('Failed to delete schedule', { description: error?.message })
    } finally {
      setActionLoading(null)
      setDeleteConfirmSchedule(null)
    }
  }, [deleteConfirmSchedule, fetchSchedules])

  // Render views
  const renderListView = () => (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="px-4 py-3 border-b border-fill-2 flex items-center justify-between shrink-0">
        <div className="flex items-center gap-2">
          <Clock size={16} strokeWidth={1.5} className="text-muted-foreground" />
          <span className="text-xs font-medium">Schedules</span>
          {schedules.length > 0 && (
            <span className="text-xs text-muted-foreground bg-muted px-1.5 py-0.5 rounded">
              {schedules.length}
            </span>
          )}
        </div>
      </div>

      {/* No Live Deployment Warning */}
      {!hasLiveDeployment && (
        <div className="mx-4 mt-3 p-3 rounded-lg bg-(--status-warning-0) border border-(--status-warning-br) flex items-start gap-2">
          <AlertTriangle size={16} strokeWidth={1.5} className="text-(--status-warning-1) shrink-0 mt-0.5" aria-hidden="true" />
          <div className="space-y-1">
            <p className="text-xs font-medium text-(--status-warning-1)">
              No live deployment
            </p>
            <p className="text-xs text-(--status-warning-1)/80">
              Deploy this workflow to create schedules
            </p>
          </div>
        </div>
      )}

      {/* Schedule List */}
      <ScrollArea className="flex-1">
        <div className="p-3">
          <ScheduleList
            schedules={schedules}
            loading={loading}
            canEdit={canEdit}
            onEdit={handleEdit}
            onPause={handlePause}
            onResume={handleResume}
            onDelete={handleDeleteConfirm}
            onViewHistory={handleViewHistory}
            actionLoading={actionLoading}
          />
        </div>
      </ScrollArea>
    </div>
  )

  const renderCreateView = () => (
    <div className="flex flex-col h-full">
      <div className="px-4 py-3 border-b border-fill-2 shrink-0">
        <h3 className="text-sm font-semibold">Create Schedule</h3>
        <p className="text-xs text-muted-foreground">{workflowName}</p>
      </div>
      <ScheduleForm
        workflowId={workflowId}
        onSuccess={handleFormSuccess}
        onCancel={handleBack}
        onSubmitRef={(submitFn) => { formSubmitRef.current = submitFn }}
        onSubmittingChange={setIsSubmitting}
        showFooter={false}
      />
    </div>
  )

  const renderEditView = () => {
    if (!selectedSchedule) return null
    return (
      <div className="flex flex-col h-full">
        <div className="px-4 py-3 border-b border-fill-2 shrink-0">
          <h3 className="text-sm font-semibold">Edit Schedule</h3>
          <p className="text-xs text-muted-foreground">{selectedSchedule.name}</p>
        </div>
        <ScheduleForm
          workflowId={workflowId}
          schedule={selectedSchedule}
          onSuccess={handleFormSuccess}
          onCancel={handleBack}
          onSubmitRef={(submitFn) => { formSubmitRef.current = submitFn }}
          onSubmittingChange={setIsSubmitting}
          showFooter={false}
        />
      </div>
    )
  }

  const renderHistoryView = () => {
    if (!selectedSchedule) return null
    return (
      <ScheduleRunList
        schedule={selectedSchedule}
        canEdit={canEdit}
        onBack={handleBack}
      />
    )
  }

  return (
    <>
      <AnimatePresence mode="wait">
        <motion.div
          key={view}
          initial={{ opacity: 0, x: view === 'list' ? -10 : 10 }}
          animate={{ opacity: 1, x: 0 }}
          exit={{ opacity: 0, x: view === 'list' ? 10 : -10 }}
          transition={{ duration: 0.15 }}
          className="h-full"
        >
          {view === 'list' && renderListView()}
          {view === 'create' && renderCreateView()}
          {view === 'edit' && renderEditView()}
          {view === 'history' && renderHistoryView()}
        </motion.div>
      </AnimatePresence>

      {/* Delete Confirmation Dialog */}
      <AlertDialog open={!!deleteConfirmSchedule} onOpenChange={(open) => !open && setDeleteConfirmSchedule(null)}>
        <AlertDialogContent className="max-w-[340px]">
          <AlertDialogHeader>
            <AlertDialogTitle className="text-sm">Delete schedule?</AlertDialogTitle>
            <AlertDialogDescription className="text-xs">
              This will permanently delete “{deleteConfirmSchedule?.name}”. This action cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel className="h-8 text-xs">Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={handleDelete}
              className="h-8 text-xs bg-destructive hover:bg-destructive/90"
            >
              {actionLoading === deleteConfirmSchedule?.id ? (
                <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" />
              ) : (
                'Delete'
              )}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
})

ScheduleTab.displayName = 'ScheduleTab'
