"""
Base class for workflow functions.

All workflow functions must inherit from BaseFunction and implement the execute method.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from enum import Enum


class ParameterType(str, Enum):
    """Supported parameter types for function configuration"""
    STRING = "string"
    NUMBER = "number"
    BOOLEAN = "boolean"
    OBJECT = "object"
    ARRAY = "array"
    SELECT = "select"  # Dropdown with options


class ParameterDefinition(BaseModel):
    """Definition of a function parameter for UI rendering"""
    name: str = Field(..., description="Parameter name")
    type: ParameterType = Field(..., description="Parameter type")
    description: str = Field(..., description="Human-readable description")
    required: bool = Field(default=True, description="Whether parameter is required")
    default: Optional[Any] = Field(None, description="Default value")
    options: Optional[List[str]] = Field(None, description="Options for SELECT type")
    placeholder: Optional[str] = Field(None, description="Placeholder text for UI")


class FunctionResult(BaseModel):
    """Standardized function result"""
    success: bool = Field(..., description="Whether function executed successfully")
    data: Optional[Any] = Field(None, description="Result data")
    error: Optional[str] = Field(None, description="Error message if failed")
    metadata: Optional[Dict[str, Any]] = Field(None, description="Additional metadata")


class BaseFunction(ABC):
    """
    Abstract base class for all workflow functions.

    Each function must define:
    - name: Unique function identifier
    - display_name: Human-readable name for UI
    - description: What the function does
    - category: Function category for grouping
    - parameters: List of parameter definitions
    - execute: The actual function logic
    """

    # Function metadata - must be overridden
    name: str = ""
    display_name: str = ""
    description: str = ""
    category: str = "general"

    @property
    @abstractmethod
    def parameters(self) -> List[ParameterDefinition]:
        """Define the parameters this function accepts"""
        pass

    @abstractmethod
    async def execute(
        self,
        inputs: Dict[str, Any],
        params: Dict[str, Any]
    ) -> FunctionResult:
        """
        Execute the function.

        Args:
            inputs: Data from workflow state (based on input_keys)
            params: Configuration parameters for this function

        Returns:
            FunctionResult with success status and data/error
        """
        pass

    def validate_params(self, params: Dict[str, Any]) -> Optional[str]:
        """
        Validate provided parameters against definitions.
        Returns error message if invalid, None if valid.
        """
        for param_def in self.parameters:
            if param_def.required and param_def.name not in params:
                # Check if there's a default value
                if param_def.default is None:
                    return f"Missing required parameter: {param_def.name}"
        return None

    def get_param(
        self,
        params: Dict[str, Any],
        name: str,
        default: Any = None
    ) -> Any:
        """Helper to get parameter with default fallback"""
        value = params.get(name)
        if value is None:
            # Check parameter definition for default
            for param_def in self.parameters:
                if param_def.name == name:
                    return param_def.default if param_def.default is not None else default
            return default
        return value

    def to_dict(self) -> Dict[str, Any]:
        """Export function metadata for API/UI"""
        return {
            "name": self.name,
            "display_name": self.display_name,
            "description": self.description,
            "category": self.category,
            "parameters": [p.model_dump() for p in self.parameters]
        }
