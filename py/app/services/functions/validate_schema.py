"""
Validate Schema Function - Validate data against JSON Schema.

Validates input data against a provided JSON Schema definition.
Useful for data validation before processing or API calls.
"""

import logging
from typing import Any, Dict, List

try:
    import jsonschema
    from jsonschema import Draft7Validator, ValidationError
    HAS_JSONSCHEMA = True
except ImportError:
    HAS_JSONSCHEMA = False

from .base import (
    BaseFunction,
    FunctionResult,
    ParameterDefinition,
    ParameterType,
)

logger = logging.getLogger(__name__)


class ValidateSchemaFunction(BaseFunction):
    """
    Validate data against a JSON Schema.

    Supports JSON Schema Draft-7 validation with detailed error messages.
    """

    name = "validate_schema"
    display_name = "Validate Schema"
    description = "Validate data against a JSON Schema definition"
    category = "validation"

    @property
    def parameters(self) -> List[ParameterDefinition]:
        return [
            ParameterDefinition(
                name="schema",
                type=ParameterType.OBJECT,
                description="JSON Schema definition to validate against",
                required=True,
                placeholder='{"type": "object", "properties": {...}}'
            ),
            ParameterDefinition(
                name="data_key",
                type=ParameterType.STRING,
                description="Key in inputs to validate (if not set, validates entire inputs)",
                required=False,
                default=None
            ),
            ParameterDefinition(
                name="strict",
                type=ParameterType.BOOLEAN,
                description="If true, fail on first error. If false, collect all errors.",
                required=False,
                default=False
            ),
            ParameterDefinition(
                name="coerce_types",
                type=ParameterType.BOOLEAN,
                description="Attempt to coerce types before validation (e.g., string to number)",
                required=False,
                default=False
            ),
        ]

    async def execute(
        self,
        inputs: Dict[str, Any],
        params: Dict[str, Any]
    ) -> FunctionResult:
        """Execute schema validation"""

        if not HAS_JSONSCHEMA:
            return FunctionResult(
                success=False,
                error="jsonschema library not installed. Run: pip install jsonschema"
            )

        # Validate required parameters
        validation_error = self.validate_params(params)
        if validation_error:
            return FunctionResult(success=False, error=validation_error)

        # Extract parameters
        schema = self.get_param(params, "schema")
        data_key = self.get_param(params, "data_key")
        strict = self.get_param(params, "strict", False)
        coerce_types = self.get_param(params, "coerce_types", False)

        if not schema:
            return FunctionResult(
                success=False,
                error="Schema is required"
            )

        # Get data to validate
        if data_key:
            data = inputs.get(data_key)
            if data is None:
                return FunctionResult(
                    success=False,
                    error=f"Input key '{data_key}' not found in inputs",
                    data={"valid": False, "errors": [f"Missing key: {data_key}"]}
                )
        else:
            data = inputs

        # Optionally coerce types
        if coerce_types:
            data = self._coerce_types(data, schema)

        try:
            # Create validator
            validator = Draft7Validator(schema)

            if strict:
                # Raise on first error
                validator.validate(data)
                return FunctionResult(
                    success=True,
                    data={
                        "valid": True,
                        "errors": [],
                        "validated_data": data
                    }
                )
            else:
                # Collect all errors
                errors = list(validator.iter_errors(data))

                if errors:
                    error_messages = []
                    for error in errors:
                        path = " -> ".join(str(p) for p in error.absolute_path) or "root"
                        error_messages.append({
                            "path": path,
                            "message": error.message,
                            "validator": error.validator,
                            "value": error.instance if not isinstance(error.instance, (dict, list)) else "..."
                        })

                    return FunctionResult(
                        success=False,
                        data={
                            "valid": False,
                            "error_count": len(errors),
                            "errors": error_messages,
                            "validated_data": None
                        },
                        error=f"Validation failed with {len(errors)} error(s)"
                    )
                else:
                    return FunctionResult(
                        success=True,
                        data={
                            "valid": True,
                            "errors": [],
                            "validated_data": data
                        }
                    )

        except jsonschema.SchemaError as e:
            return FunctionResult(
                success=False,
                error=f"Invalid schema: {e.message}",
                data={"valid": False, "errors": [f"Schema error: {e.message}"]}
            )
        except Exception as e:
            logger.error(f"Schema validation failed: {e}")
            return FunctionResult(
                success=False,
                error=f"Validation error: {str(e)}",
                data={"valid": False, "errors": [str(e)]}
            )

    def _coerce_types(self, data: Any, schema: Dict) -> Any:
        """
        Attempt to coerce data types based on schema.
        Handles simple cases like string -> number, string -> boolean.
        """
        if not isinstance(schema, dict):
            return data

        schema_type = schema.get("type")

        if schema_type == "number" or schema_type == "integer":
            if isinstance(data, str):
                try:
                    if schema_type == "integer":
                        return int(data)
                    return float(data)
                except (ValueError, TypeError):
                    pass

        elif schema_type == "boolean":
            if isinstance(data, str):
                if data.lower() in ("true", "1", "yes"):
                    return True
                elif data.lower() in ("false", "0", "no"):
                    return False

        elif schema_type == "string":
            if not isinstance(data, str):
                return str(data)

        elif schema_type == "array":
            if isinstance(data, list) and "items" in schema:
                return [self._coerce_types(item, schema["items"]) for item in data]

        elif schema_type == "object":
            if isinstance(data, dict) and "properties" in schema:
                result = {}
                for key, value in data.items():
                    if key in schema["properties"]:
                        result[key] = self._coerce_types(value, schema["properties"][key])
                    else:
                        result[key] = value
                return result

        return data
