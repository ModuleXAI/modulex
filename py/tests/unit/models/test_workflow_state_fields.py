import pytest
from pydantic import ValidationError

from app.models.workflow_schemas import StateField, StateFieldType, StateSchema


def test_canvas_decimal_inputs_use_the_workflow_float_type():
    fields = {
        "crashFree": {"type": "number", "required": True, "default": 99.94},
        "checkout": {"type": "float"},
        "issues": {"type": "integer"},
    }
    state = StateSchema(fields=fields)
    assert state.fields["crashFree"].type is StateFieldType.FLOAT
    assert state.fields["crashFree"].default == 99.94
    assert state.fields["crashFree"].required
    assert state.fields["checkout"].type is StateFieldType.FLOAT
    assert state.fields["issues"].type is StateFieldType.INTEGER
    assert fields["crashFree"]["type"] == "number"
    assert state.model_dump(mode="json")["fields"]["crashFree"]["type"] == "float"


def test_unknown_state_field_types_are_rejected():
    with pytest.raises(ValidationError):
        StateField(type="unknown")
