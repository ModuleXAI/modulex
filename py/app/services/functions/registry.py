"""
Function Registry - Dynamically loads and manages workflow functions.

Functions are auto-discovered from this package. Any module with a class
inheriting from BaseFunction will be automatically registered.
"""

import importlib
import pkgutil
import logging
from typing import Dict, List, Optional, Type
from pathlib import Path

from .base import BaseFunction

logger = logging.getLogger(__name__)


class FunctionRegistry:
    """
    Central registry for all workflow functions.

    Provides:
    - Auto-discovery of functions in the functions package
    - Function lookup by name
    - Function metadata for UI
    """

    _instance: Optional["FunctionRegistry"] = None
    _functions: Dict[str, BaseFunction] = {}
    _initialized: bool = False

    def __new__(cls) -> "FunctionRegistry":
        """Singleton pattern"""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        """Initialize and discover functions"""
        if not self._initialized:
            self._discover_functions()
            FunctionRegistry._initialized = True

    def _discover_functions(self) -> None:
        """
        Auto-discover all function classes in this package.
        Scans for modules and finds classes inheriting from BaseFunction.
        """
        # Get the directory of this package
        package_dir = Path(__file__).parent

        # Iterate through all Python files in the directory
        for module_info in pkgutil.iter_modules([str(package_dir)]):
            # Skip base, registry, and __init__
            if module_info.name in ("base", "registry", "__init__"):
                continue

            try:
                # Import the module
                module = importlib.import_module(
                    f".{module_info.name}",
                    package="app.services.functions"
                )

                # Find all classes that inherit from BaseFunction
                for attr_name in dir(module):
                    attr = getattr(module, attr_name)

                    # Check if it's a class and inherits from BaseFunction
                    if (
                        isinstance(attr, type) and
                        issubclass(attr, BaseFunction) and
                        attr is not BaseFunction and
                        hasattr(attr, 'name') and
                        attr.name  # Has a non-empty name
                    ):
                        # Instantiate and register
                        func_instance = attr()
                        self._functions[func_instance.name] = func_instance
                        logger.info(f"Registered function: {func_instance.name}")

            except Exception as e:
                logger.error(f"Failed to load function module {module_info.name}: {e}")

        logger.info(f"Function discovery complete. Loaded {len(self._functions)} functions.")

    def get(self, name: str) -> Optional[BaseFunction]:
        """Get a function by name"""
        return self._functions.get(name)

    def exists(self, name: str) -> bool:
        """Check if a function exists"""
        return name in self._functions

    def list_all(self) -> List[Dict]:
        """List all available functions with metadata"""
        return [func.to_dict() for func in self._functions.values()]

    def list_by_category(self, category: str) -> List[Dict]:
        """List functions filtered by category"""
        return [
            func.to_dict()
            for func in self._functions.values()
            if func.category == category
        ]

    def get_categories(self) -> List[str]:
        """Get all unique categories"""
        return list(set(func.category for func in self._functions.values()))

    def reload(self) -> None:
        """Force reload all functions (useful for development)"""
        self._functions.clear()
        FunctionRegistry._initialized = False
        self._discover_functions()
        FunctionRegistry._initialized = True


# Global registry instance
function_registry = FunctionRegistry()


def get_function(name: str) -> Optional[BaseFunction]:
    """Convenience function to get a function by name"""
    return function_registry.get(name)


def list_functions() -> List[Dict]:
    """Convenience function to list all functions"""
    return function_registry.list_all()
