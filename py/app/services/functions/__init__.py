"""
Workflow Functions Package

This package contains all built-in workflow functions.
Functions are auto-discovered and registered when the package is imported.

Usage:
    from app.services.functions import function_registry, get_function, list_functions

    # Get a specific function
    http_func = get_function("http_request")
    result = await http_func.execute(inputs, params)

    # List all available functions
    all_functions = list_functions()

    # Get functions by category
    integration_funcs = function_registry.list_by_category("integration")
"""

from .base import (
    BaseFunction,
    FunctionResult,
    ParameterDefinition,
    ParameterType,
)
from .registry import (
    FunctionRegistry,
    function_registry,
    get_function,
    list_functions,
)

__all__ = [
    # Base classes
    "BaseFunction",
    "FunctionResult",
    "ParameterDefinition",
    "ParameterType",
    # Registry
    "FunctionRegistry",
    "function_registry",
    "get_function",
    "list_functions",
]
