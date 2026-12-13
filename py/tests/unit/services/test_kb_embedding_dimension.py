"""Embedding-dimension correctness for knowledge bases.

`kb_chunks.embedding` is a FIXED-width pgvector column, so every embedding config must resolve to
EMBEDDING_COLUMN_DIMENSION. Auto-discovery previously returned the catalog's FIRST is_embedding
model together with its NATIVE width — and the catalog lists text-embedding-3-large (3072) before
text-embedding-3-small (1536) — so any KB created WITHOUT an explicit embedding_config was
configured for 3072 and could never ingest. The failure surfaced as a document stuck in
"processing" forever, because the resulting DB error also poisoned the session the worker used to
record the failure.
"""
from __future__ import annotations

import uuid

import pytest

from app.models.knowledge_base import EMBEDDING_COLUMN_DIMENSION, KBChunk
from app.services.knowledge.knowledge_base_service import (
    DEFAULT_EMBEDDING_CONFIG,
    KnowledgeBaseService,
    KnowledgeBaseValidationError,
)


def test_column_dimension_is_the_single_source_of_truth():
    """The constant must actually match the mapped column, or every other guard is meaningless."""
    col_type = str(KBChunk.__table__.columns["embedding"].type)
    assert str(EMBEDDING_COLUMN_DIMENSION) in col_type, col_type


def test_default_config_agrees_with_the_column():
    assert DEFAULT_EMBEDDING_CONFIG["dimension"] == EMBEDDING_COLUMN_DIMENSION


# ------------------------------------------------------ creation-time validation

def _svc():
    return KnowledgeBaseService.__new__(KnowledgeBaseService)


def test_explicit_mismatched_dimension_is_rejected():
    """The regression: 3072 used to pass the [64,4096] range check and fail later at ingest."""
    with pytest.raises(KnowledgeBaseValidationError) as excinfo:
        _svc()._validate_embedding_config({"dimension": 3072})
    assert "3072" in str(excinfo.value)


def test_matching_dimension_is_accepted():
    merged = _svc()._validate_embedding_config({"dimension": EMBEDDING_COLUMN_DIMENSION})
    assert merged["dimension"] == EMBEDDING_COLUMN_DIMENSION


def test_large_model_with_column_dimension_is_allowed():
    """text-embedding-3-large + dimension 1536 is valid: `dimensions` truncates the output.

    This is the configuration that already works in production, so it must not be rejected.
    """
    merged = _svc()._validate_embedding_config(
        {"model_id": "text-embedding-3-large", "dimension": EMBEDDING_COLUMN_DIMENSION}
    )
    assert merged["model_id"] == "text-embedding-3-large"
    assert merged["dimension"] == EMBEDDING_COLUMN_DIMENSION


def test_omitted_dimension_falls_back_to_the_default():
    merged = _svc()._validate_embedding_config({"model_id": "text-embedding-3-small"})
    assert merged["dimension"] == EMBEDDING_COLUMN_DIMENSION


def test_non_integer_dimension_is_rejected():
    with pytest.raises(KnowledgeBaseValidationError):
        _svc()._validate_embedding_config({"dimension": "1536"})


# ------------------------------------------------------ auto-discovery selection

class _Result:
    def __init__(self, value=None, rows=None):
        self._value = value
        self._rows = rows or []

    def scalar_one_or_none(self):
        return self._value

    def scalars(self):
        return self

    def all(self):
        return self._rows


class _Cred:
    def __init__(self):
        self.credential_id = uuid.uuid4()
        self.integration_name = "modulexai"


class _Catalog:
    """Catalog ordered exactly like production: the 3072 model comes FIRST."""

    models = [
        {"id": "text-embedding-3-large", "is_embedding": True, "embedding_dimension": 3072,
         "provider_id": "openai"},
        {"id": "text-embedding-3-small", "is_embedding": True, "embedding_dimension": 1536,
         "provider_id": "openai"},
    ]


class _FakeDB:
    def __init__(self, catalog):
        self._catalog = catalog
        self._calls = 0

    async def execute(self, *a, **k):
        self._calls += 1
        if self._calls == 1:
            return _Result(rows=[_Cred()])  # credential lookup
        return _Result(value=self._catalog)  # catalog lookup


async def test_autodiscovery_prefers_the_natively_matching_model():
    """Must NOT just take the first is_embedding entry — that is the 3072 one."""
    svc = _svc()
    svc.db = _FakeDB(_Catalog())
    _, integration, provider, model_id, dimension = await svc._find_embedding_credential(
        str(uuid.uuid4())
    )
    assert dimension == EMBEDDING_COLUMN_DIMENSION, "auto-discovery must yield the column width"
    assert model_id == "text-embedding-3-small", "should pick the natively-1536 model"
    assert integration == "modulexai" and provider == "openai"


async def test_autodiscovery_forces_column_width_when_only_wide_models_exist():
    """With no natively-1536 model, still return the column width (`dimensions` truncates)."""

    class _OnlyLarge:
        models = [
            {"id": "text-embedding-3-large", "is_embedding": True, "embedding_dimension": 3072,
             "provider_id": "openai"},
        ]

    svc = _svc()
    svc.db = _FakeDB(_OnlyLarge())
    _, _, _, model_id, dimension = await svc._find_embedding_credential(str(uuid.uuid4()))
    assert model_id == "text-embedding-3-large"
    assert dimension == EMBEDDING_COLUMN_DIMENSION, "never return a width the column cannot store"


# ------------------------------------------------------ repair migration shape

def test_repair_migration_only_touches_chunk_free_kbs():
    from migrations.schema.fix_kb_embedding_dimension import (
        REPAIR_SQL, SELECT_MISMATCHED_SQL,
    )

    # It must SEE the chunk count so it can refuse to rewrite a KB that already holds vectors.
    assert "chunk_count" in SELECT_MISMATCHED_SQL
    assert "kb_chunks" in SELECT_MISMATCHED_SQL
    # And it must only rewrite the dimension key, not clobber the whole config.
    assert "jsonb_set" in REPAIR_SQL and "'{dimension}'" in REPAIR_SQL


def test_repair_migration_types_the_to_jsonb_argument():
    """to_jsonb() is polymorphic, so an untyped bind parameter makes Postgres refuse the call.

    The first deploy of this migration failed at startup with "could not determine polymorphic type
    because input has type unknown". Only an explicit CAST resolves the overload. This assertion is
    a shape check, not an execution test — the fix was verified by running the module against a real
    asyncpg connection.
    """
    from migrations.schema.fix_kb_embedding_dimension import REPAIR_SQL

    assert "to_jsonb(CAST(:dim_int AS integer))" in REPAIR_SQL, REPAIR_SQL
