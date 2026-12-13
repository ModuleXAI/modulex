"""Unit tests for null_credential_refs_in_schema — the pure recursive null-out that
removes a deleted credential from workflow / deployment schemas (Q3 cleanup).

Covers both node-config storage formats (wrapped under 'config' vs direct at root),
tool-list members, the required knowledge-node credential, nested embedding_config,
non-matching credentials being preserved, and input immutability.
"""
import copy

from app.services.credential_service import null_credential_refs_in_schema

TARGET = "939f74dc-7b2f-473c-b87d-b95c30c32fd3"
OTHER = "11111111-2222-3333-4444-555555555555"


def _sample_schema():
    return {
        "nodes": [
            # wrapped: node.config.llm_config.credential_id
            {"id": "n1", "type": "llm",
             "config": {"llm_config": {"integration_name": "openai", "credential_id": TARGET}}},
            # direct + tool list (one matches, one is a different credential)
            {"id": "n2", "type": "tool",
             "tool_config": {"tools": [
                 {"service_name": "web_search", "credential_id": TARGET},
                 {"service_name": "create_issue", "credential_id": OTHER},
             ]}},
            # knowledge node: required credential_id + nested embedding_config credential_id
            {"id": "n3", "type": "knowledge",
             "knowledge_config": {"credential_id": TARGET,
                                  "embedding_config": {"integration_name": "openai",
                                                       "credential_id": TARGET}}},
            # already-null and a non-credential field that happens to hold the uuid as a value
            {"id": "n4", "type": "llm", "llm_config": {"credential_id": None}},
        ],
    }


def test_clears_all_matching_refs_across_formats():
    schema = _sample_schema()
    new_schema, count = null_credential_refs_in_schema(schema, TARGET)
    # n1 wrapped + n2 tool[0] + n3 required + n3 embedding = 4
    assert count == 4
    assert new_schema["nodes"][0]["config"]["llm_config"]["credential_id"] is None
    assert new_schema["nodes"][1]["tool_config"]["tools"][0]["credential_id"] is None
    assert new_schema["nodes"][2]["knowledge_config"]["credential_id"] is None
    assert new_schema["nodes"][2]["knowledge_config"]["embedding_config"]["credential_id"] is None


def test_preserves_other_credentials():
    schema = _sample_schema()
    new_schema, _ = null_credential_refs_in_schema(schema, TARGET)
    # A different credential pinned on another tool must NOT be touched.
    assert new_schema["nodes"][1]["tool_config"]["tools"][1]["credential_id"] == OTHER


def test_input_is_not_mutated():
    schema = _sample_schema()
    snapshot = copy.deepcopy(schema)
    null_credential_refs_in_schema(schema, TARGET)
    assert schema == snapshot  # pure function — original untouched


def test_no_match_returns_zero_and_equal_structure():
    schema = _sample_schema()
    new_schema, count = null_credential_refs_in_schema(schema, "00000000-0000-0000-0000-000000000000")
    assert count == 0
    assert new_schema == schema


def test_only_credential_id_key_is_targeted():
    # A matching value stored under a different key must be left alone.
    schema = {"nodes": [{"id": "x", "some_other_id": TARGET, "credential_id": TARGET}]}
    new_schema, count = null_credential_refs_in_schema(schema, TARGET)
    assert count == 1
    assert new_schema["nodes"][0]["credential_id"] is None
    assert new_schema["nodes"][0]["some_other_id"] == TARGET
