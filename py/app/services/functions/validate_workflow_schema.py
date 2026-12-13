"""
Validate Workflow Schema Function - Validate workflow against Pydantic WorkflowDefinition.

Validates the generated workflow package against the actual Pydantic models
to catch validation errors before the workflow is saved or executed.
"""

import logging
from typing import Any, Dict, List

from pydantic import ValidationError

from .base import (
    BaseFunction,
    FunctionResult,
    ParameterDefinition,
    ParameterType,
)

logger = logging.getLogger(__name__)


class ValidateWorkflowSchemaFunction(BaseFunction):
    """
    Validate workflow against the actual Pydantic WorkflowDefinition model.

    This catches real validation errors like:
    - Missing required fields (source_key, output_key in transformer_config)
    - Invalid field types
    - Invalid enum values
    """

    name = "validate_workflow_schema"
    display_name = "Validate Workflow Schema"
    description = "Validate workflow against the Pydantic WorkflowDefinition model"
    category = "validation"

    @property
    def parameters(self) -> List[ParameterDefinition]:
        return [
            ParameterDefinition(
                name="data_key",
                type=ParameterType.STRING,
                description="Key in inputs containing the workflow package to validate",
                required=False,
                default="generated_workflow"
            ),
        ]

    async def execute(
        self,
        inputs: Dict[str, Any],
        params: Dict[str, Any]
    ) -> FunctionResult:
        """Execute Pydantic workflow schema validation"""

        # Get data key
        data_key = self.get_param(params, "data_key", "generated_workflow")

        # Get the workflow package to validate
        workflow_package = inputs.get(data_key)

        if not workflow_package:
            return FunctionResult(
                success=False,
                error=f"No data found at key '{data_key}'",
                data={
                    "valid": False,
                    "errors": [f"Missing data at key: {data_key}"]
                }
            )

        # Extract the workflow definition from the package
        if isinstance(workflow_package, dict):
            workflow_def = workflow_package.get("workflow")
        else:
            workflow_def = workflow_package

        if not workflow_def:
            return FunctionResult(
                success=False,
                error="No 'workflow' key found in the package",
                data={
                    "valid": False,
                    "errors": ["Missing 'workflow' key in package"]
                }
            )

        # Pre-validation: Check for __start__ and __end__ in nodes array
        # These are VIRTUAL nodes and should NOT be in the nodes array
        # Note: __end__ edges are now OPTIONAL - nodes without outgoing edges auto-terminate
        nodes = workflow_def.get("nodes", [])
        virtual_node_errors = []
        for i, node in enumerate(nodes):
            if isinstance(node, dict):
                node_id = node.get("id", "")
                if node_id in ("__start__", "__end__"):
                    virtual_node_errors.append(
                        f"nodes -> {i} -> id: '{node_id}' is a VIRTUAL node and must NOT be in the nodes array. "
                        f"Remove this node - __start__ only appears in edges, __end__ edges are optional (auto-detected)."
                    )

        if virtual_node_errors:
            logger.warning(
                f"[validate_workflow_schema] Found virtual nodes in nodes array: {virtual_node_errors}"
            )
            return FunctionResult(
                success=False,
                error=f"Found {len(virtual_node_errors)} virtual node(s) in nodes array",
                data={
                    "valid": False,
                    "error_count": len(virtual_node_errors),
                    "errors": virtual_node_errors,
                    "error_details": [
                        {"path": f"nodes -> {i}", "message": err, "type": "virtual_node_error"}
                        for i, err in enumerate(virtual_node_errors)
                    ],
                    "validated_data": None
                }
            )

        try:
            # Import the Pydantic model
            from app.models.workflow_schemas import WorkflowDefinition

            # Validate against the Pydantic model
            validated = WorkflowDefinition.model_validate(workflow_def)

            logger.info(
                f"[validate_workflow_schema] Validation successful for workflow: "
                f"{validated.metadata.name if validated.metadata else 'unknown'}"
            )

            # Return success with the validated data
            return FunctionResult(
                success=True,
                data={
                    "valid": True,
                    "errors": [],
                    "validated_data": workflow_package,  # Return the full package
                    "message": "Workflow schema validation passed"
                }
            )

        except ValidationError as e:
            # Extract detailed error information
            errors = []
            error_details = []

            for error in e.errors():
                # Build the path to the error
                path = " -> ".join(str(p) for p in error.get("loc", []))
                msg = error.get("msg", "Unknown error")
                error_type = error.get("type", "unknown")
                input_value = error.get("input")

                # Format the error message
                if input_value is None:
                    value_str = "null/None"
                elif isinstance(input_value, (dict, list)):
                    value_str = f"({type(input_value).__name__})"
                else:
                    value_str = str(input_value)[:50]

                error_msg = f"{path}: {msg} (got: {value_str})"
                errors.append(error_msg)

                error_details.append({
                    "path": path,
                    "message": msg,
                    "type": error_type,
                    "input": value_str
                })

            logger.warning(
                f"[validate_workflow_schema] Validation failed with {len(errors)} errors: "
                f"{errors[:3]}..."  # Log first 3 errors
            )

            return FunctionResult(
                success=False,
                error=f"Workflow validation failed with {len(errors)} error(s)",
                data={
                    "valid": False,
                    "error_count": len(errors),
                    "errors": errors,
                    "error_details": error_details,
                    "validated_data": None
                }
            )

        except ImportError as e:
            logger.error(f"[validate_workflow_schema] Failed to import WorkflowDefinition: {e}")
            return FunctionResult(
                success=False,
                error=f"Failed to import WorkflowDefinition model: {str(e)}",
                data={
                    "valid": False,
                    "errors": [f"Import error: {str(e)}"]
                }
            )

        except Exception as e:
            logger.error(f"[validate_workflow_schema] Unexpected error: {e}", exc_info=True)
            return FunctionResult(
                success=False,
                error=f"Validation error: {str(e)}",
                data={
                    "valid": False,
                    "errors": [str(e)]
                }
            )
