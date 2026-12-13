"""Normalized workflow graph rows (Architecture v2, phase 1).

The authoritative store during the transition is still ``workflows.workflow_schema`` (one JSONB
document). These tables are a **derived read-model** projected from it, so that later phases can
read one node — or the graph without its configs — instead of the whole document. Production
measurement that motivates this: the average workflow serialises to ~3,030 tokens and the largest
real one to 15,014, and a tool result stays in the model's context for the rest of the turn, so a
single full read is re-sent on every subsequent model call.

Why derived and not dual-written: ``workflow_schema`` is assigned from 16 call sites across 6
modules with no choke point, and ``workflows.edit_version`` is bumped by only one of them (the
WebSocket collaboration path), so it cannot serve as a staleness signal. Instead
``WorkflowGraphSync.source_hash`` records the content hash the rows were built from and the rows
are rebuilt whenever it differs. A missed write therefore cannot desync anything — it can only
trigger a rebuild on the next read.

Phase 9 inverts the relationship: these tables become authoritative and the JSONB column is
dropped from the draft row. Deployment snapshots keep their document form, deliberately — they are
immutable, so normalising them buys nothing, and a frozen loose record is what survives an engine
change without a migration.
"""
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID

from app.core.database import Base


# Node/edge identifiers are the generator's 21-char ids (e.g. "CxAnA6mU1ADl2gP2LJCn-") plus the
# reserved "__start__". 64 leaves room without inviting unbounded keys.
_ID_LEN = 64


class WorkflowNode(Base):
    """One row per node of a workflow's current draft graph."""

    __tablename__ = "workflow_nodes"

    workflow_id = Column(
        PG_UUID(as_uuid=True),
        ForeignKey("workflows.id", ondelete="CASCADE"),
        primary_key=True,
    )
    id = Column(String(_ID_LEN), primary_key=True)

    type = Column(String(40), nullable=False)
    name = Column(Text, nullable=True)
    description = Column(Text, nullable=True)

    # Canvas geometry. First-class columns, never inside `config`, so a projection that the model
    # reads simply does not select them — and so a drag can update geometry without rewriting the
    # graph.
    position_x = Column(Integer, nullable=True)
    position_y = Column(Integer, nullable=True)

    # 'horizontal' (input left / output right) or 'vertical' (input top / output bottom).
    # A node-level RENDER property: an edge names its ports, the node decides where they sit.
    port_orientation = Column(String(12), nullable=False, default="horizontal")

    enabled = Column(Boolean, nullable=False, default=True)

    # Container membership (a loop's body nodes point at the loop node). Deliberately NOT a
    # foreign key to (workflow_id, id): a projection rebuild deletes and re-inserts every row of
    # the workflow, and a self-referencing FK would order that rebuild for no benefit.
    parent_id = Column(String(_ID_LEN), nullable=True)

    # Last measured or estimated render height — a layout input, never an execution input.
    render_height = Column(Integer, nullable=True)

    # Type-specific configuration, stored LOOSE. Typed validation belongs at compile time, not
    # write time: that is what lets an engine change reinterpret stored records instead of
    # migrating them. (The `conditional` split cost a data migration, a back-compat normalizer, a
    # two-PR rollout and verification against 89 legacy rows — all of it because the stored form
    # was validated on write.)
    config = Column(JSONB, nullable=False, default=dict)
    retry_config = Column(JSONB, nullable=True)

    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_workflow_nodes_workflow", "workflow_id"),
        Index("ix_workflow_nodes_workflow_type", "workflow_id", "type"),
        Index("ix_workflow_nodes_parent", "workflow_id", "parent_id"),
    )

    def __repr__(self) -> str:
        return f"<WorkflowNode(workflow={self.workflow_id}, id={self.id!r}, type={self.type!r})>"


class WorkflowEdge(Base):
    """One row per edge of a workflow's current draft graph."""

    __tablename__ = "workflow_edges"

    workflow_id = Column(
        PG_UUID(as_uuid=True),
        ForeignKey("workflows.id", ondelete="CASCADE"),
        primary_key=True,
    )
    id = Column(String(_ID_LEN), primary_key=True)

    source_node_id = Column(String(_ID_LEN), nullable=False)
    target_node_id = Column(String(_ID_LEN), nullable=False)

    # Which port the edge leaves from / arrives at. SERVER-DERIVED from the source node's routing
    # configuration, never authored by a model or a client — routing stays declared in one place
    # (the routing node's own config) while the canvas and the layout engine still get the handle
    # identity they need. See derive_source_port().
    source_port = Column(String(_ID_LEN), nullable=False, default="out")
    target_port = Column(String(_ID_LEN), nullable=False, default="in")

    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_workflow_edges_workflow", "workflow_id"),
        Index("ix_workflow_edges_source", "workflow_id", "source_node_id"),
        Index("ix_workflow_edges_target", "workflow_id", "target_node_id"),
    )

    def __repr__(self) -> str:
        return (
            f"<WorkflowEdge({self.source_node_id}:{self.source_port} -> "
            f"{self.target_node_id}:{self.target_port})>"
        )


class WorkflowGraphSync(Base):
    """Records which version of ``workflows.workflow_schema`` the rows were projected from.

    ``source_hash`` is a content hash of the canonicalised source document. Comparing it is what
    makes the projection self-healing: no write site has to remember to do anything, because a
    stale hash is indistinguishable from a hash that was never written.

    Transitional — dropped in phase 9 when the rows become authoritative.
    """

    __tablename__ = "workflow_graph_sync"

    workflow_id = Column(
        PG_UUID(as_uuid=True),
        ForeignKey("workflows.id", ondelete="CASCADE"),
        primary_key=True,
    )
    source_hash = Column(String(64), nullable=False)
    node_count = Column(Integer, nullable=False, default=0)
    edge_count = Column(Integer, nullable=False, default=0)
    synced_at = Column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    def __repr__(self) -> str:
        return (
            f"<WorkflowGraphSync(workflow={self.workflow_id}, "
            f"nodes={self.node_count}, edges={self.edge_count})>"
        )
