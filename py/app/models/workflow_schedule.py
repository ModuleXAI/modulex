"""
Workflow Schedule Database Models

Stores scheduled workflow executions with cron/interval support.
Enables periodic workflow runs with execution history tracking.
"""
from sqlalchemy import (
    Column, String, DateTime, Boolean, Text, ForeignKey,
    Index, CheckConstraint, Integer, Float
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from datetime import datetime
import uuid

from ..core.database import Base


class WorkflowSchedule(Base):
    """
    Workflow Schedule model for periodic workflow execution.

    Supports both interval-based (every X seconds) and cron-based scheduling.
    When triggered, uses workflow's live_deployment_id to get the deployed schema.
    """
    __tablename__ = "workflow_schedules"

    # ==================== Primary Key ====================
    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )

    # ==================== Ownership & References ====================
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    workflow_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workflows.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    created_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    # ==================== Schedule Configuration ====================
    name = Column(
        String(255),
        nullable=False
    )

    description = Column(
        Text,
        nullable=True
    )

    schedule_type = Column(
        String(20),
        nullable=False
    )  # 'interval' or 'cron'

    # Interval-based scheduling
    interval_seconds = Column(
        Integer,
        nullable=True
    )  # Run every X seconds (minimum 60)

    # Cron-based scheduling
    cron_expression = Column(
        String(100),
        nullable=True
    )  # Standard cron: "0 9 * * *" (daily at 9am)

    timezone = Column(
        String(50),
        nullable=False,
        default='UTC'
    )  # User's timezone for cron evaluation

    # ==================== Execution Configuration ====================
    input = Column(
        JSONB,
        nullable=False,
        default=dict
    )  # Input parameters to pass to workflow (overrides deployment defaults)

    config = Column(
        JSONB,
        nullable=False,
        default=dict
    )  # Execution config (timeout, etc.)

    # ==================== State ====================
    is_active = Column(
        Boolean,
        nullable=False,
        default=True,
        index=True
    )

    next_run_at = Column(
        DateTime(timezone=True),
        nullable=True,
        index=True
    )  # Next scheduled execution time (UTC)

    last_run_at = Column(
        DateTime(timezone=True),
        nullable=True
    )

    last_run_status = Column(
        String(20),
        nullable=True
    )  # succeeded, failed, cancelled

    last_run_id = Column(
        String(255),
        nullable=True
    )  # Reference to last workflow run_id

    # ==================== Statistics ====================
    total_runs = Column(
        Integer,
        nullable=False,
        default=0
    )

    successful_runs = Column(
        Integer,
        nullable=False,
        default=0
    )

    failed_runs = Column(
        Integer,
        nullable=False,
        default=0
    )

    # ==================== Timestamps ====================
    created_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False,
        index=True
    )

    updated_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False
    )

    # ==================== Relationships ====================
    runs = relationship(
        "WorkflowScheduleRun",
        back_populates="schedule",
        cascade="all, delete-orphan",
        lazy="dynamic"
    )

    # ==================== Table Constraints & Indexes ====================
    __table_args__ = (
        # Schedule type constraint
        CheckConstraint(
            "schedule_type IN ('interval', 'cron')",
            name='check_schedule_type'
        ),

        # Ensure valid schedule configuration
        CheckConstraint(
            "(schedule_type = 'interval' AND interval_seconds IS NOT NULL AND interval_seconds >= 60) OR "
            "(schedule_type = 'cron' AND cron_expression IS NOT NULL)",
            name='check_valid_schedule_config'
        ),

        # Partial index for due schedules (most important for performance)
        Index(
            'idx_schedules_due',
            'next_run_at',
            postgresql_where="is_active = TRUE",
            info={
                'priority': 'P0',
                'impact': 'Critical for scheduler tick performance',
                'usage': 'SELECT ... WHERE is_active AND next_run_at <= NOW()'
            }
        ),

        # Organization schedules listing
        Index(
            'idx_schedules_org',
            'organization_id', 'is_active',
            info={
                'priority': 'P1',
                'impact': 'Fast schedule listing per organization',
                'usage': 'Schedule management page'
            }
        ),

        # Workflow schedules
        Index(
            'idx_schedules_workflow',
            'workflow_id', 'is_active',
            info={
                'priority': 'P1',
                'impact': 'Fast schedule lookup per workflow',
                'usage': 'Workflow detail page, schedule count'
            }
        ),
    )

    def __repr__(self):
        return (f"<WorkflowSchedule(id={self.id}, name='{self.name}', "
                f"type='{self.schedule_type}', active={self.is_active})>")


class WorkflowScheduleRun(Base):
    """
    Workflow Schedule Run model for execution history tracking.

    Records each scheduled execution with timing, status, and results.
    """
    __tablename__ = "workflow_schedule_runs"

    # ==================== Primary Key ====================
    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )

    # ==================== References ====================
    schedule_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workflow_schedules.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    workflow_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workflows.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    # ==================== Execution Details ====================
    run_id = Column(
        String(255),
        nullable=True,
        index=True
    )  # Workflow execution run_id

    thread_id = Column(
        String(255),
        nullable=True
    )

    chat_id = Column(
        UUID(as_uuid=True),
        nullable=True
    )

    # ==================== Timing ====================
    scheduled_at = Column(
        DateTime(timezone=True),
        nullable=False
    )  # When it was supposed to run

    started_at = Column(
        DateTime(timezone=True),
        nullable=True
    )  # When execution actually started

    completed_at = Column(
        DateTime(timezone=True),
        nullable=True
    )

    duration_seconds = Column(
        Float,
        nullable=True
    )

    # ==================== Status ====================
    status = Column(
        String(20),
        nullable=False,
        default='pending',
        index=True
    )  # pending, running, succeeded, failed, cancelled, skipped

    error_message = Column(
        Text,
        nullable=True
    )

    # ==================== Snapshots ====================
    input_snapshot = Column(
        JSONB,
        nullable=True
    )  # Input at execution time

    output_summary = Column(
        JSONB,
        nullable=True
    )  # Execution result summary

    # ==================== Metadata ====================
    triggered_by = Column(
        String(50),
        nullable=False,
        default='scheduler'
    )  # scheduler, manual, retry

    deployment_id = Column(
        UUID(as_uuid=True),
        nullable=True
    )  # Which deployment was used

    # ==================== Timestamps ====================
    created_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False
    )

    # ==================== Relationships ====================
    schedule = relationship(
        "WorkflowSchedule",
        back_populates="runs"
    )

    # ==================== Table Constraints & Indexes ====================
    __table_args__ = (
        # Status constraint
        CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed', 'cancelled', 'skipped')",
            name='check_run_status'
        ),

        # Triggered by constraint
        CheckConstraint(
            "triggered_by IN ('scheduler', 'manual', 'retry')",
            name='check_triggered_by'
        ),

        # Schedule runs listing (newest first)
        Index(
            'idx_schedule_runs_history',
            'schedule_id', 'scheduled_at',
            info={
                'priority': 'P0',
                'impact': 'Fast run history listing',
                'usage': 'Schedule detail page, run history'
            }
        ),

        # Status filtering
        Index(
            'idx_schedule_runs_status',
            'schedule_id', 'status',
            info={
                'priority': 'P1',
                'impact': 'Fast status-based filtering',
                'usage': 'Failed runs list, retry functionality'
            }
        ),
    )

    def __repr__(self):
        return (f"<WorkflowScheduleRun(id={self.id}, schedule_id={self.schedule_id}, "
                f"status='{self.status}')>")
