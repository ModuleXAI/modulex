"""
Sync Workflow Builder Details

This migration syncs workflow builder node metadata (functions, transformers) to the database.
Runs on every deployment to ensure database matches code definitions.

Sources:
- Functions: Auto-discovered from py/app/services/functions/
- Transformers: Defined in TransformOperationType enum with metadata

Strategy: TRUNCATE & RELOAD to ensure clean sync
"""
import logging as _logging
startup_log = _logging.getLogger(__name__)

import sys
from pathlib import Path
from datetime import datetime

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.core.database import AsyncSessionLocal
from app.models.workflow_builder_details import WorkflowBuilderDetail
from sqlalchemy import delete


# ==================== Transformer Operation Definitions ====================
# These define the metadata for each transformer operation

TRANSFORMER_OPERATIONS = [
    # String Operations
    {
        "name": "uppercase",
        "display_name": "Uppercase",
        "description": "Convert string to uppercase",
        "category": "string",
        "parameters": [
            {"name": "field", "type": "string", "required": False, "description": "Field to transform (for objects)"}
        ],
        "examples": {
            "basic": {"type": "uppercase"},
            "with_field": {"type": "uppercase", "field": "name"}
        },
        "extra_info": {"input_type": "string", "output_type": "string"}
    },
    {
        "name": "lowercase",
        "display_name": "Lowercase",
        "description": "Convert string to lowercase",
        "category": "string",
        "parameters": [
            {"name": "field", "type": "string", "required": False, "description": "Field to transform (for objects)"}
        ],
        "examples": {
            "basic": {"type": "lowercase"}
        },
        "extra_info": {"input_type": "string", "output_type": "string"}
    },
    {
        "name": "trim",
        "display_name": "Trim",
        "description": "Remove leading and trailing whitespace",
        "category": "string",
        "parameters": [
            {"name": "field", "type": "string", "required": False, "description": "Field to transform (for objects)"}
        ],
        "examples": {
            "basic": {"type": "trim"}
        },
        "extra_info": {"input_type": "string", "output_type": "string"}
    },
    {
        "name": "concat",
        "display_name": "Concatenate",
        "description": "Concatenate strings with a separator",
        "category": "string",
        "parameters": [
            {"name": "values", "type": "array", "required": True, "description": "Values to concatenate (use $field for state refs)"},
            {"name": "separator", "type": "string", "required": False, "default": "", "description": "Separator between values"}
        ],
        "examples": {
            "basic": {"type": "concat", "params": {"values": ["$first_name", " ", "$last_name"]}}
        },
        "extra_info": {"input_type": "any", "output_type": "string"}
    },
    {
        "name": "split",
        "display_name": "Split",
        "description": "Split string into array by delimiter",
        "category": "string",
        "parameters": [
            {"name": "delimiter", "type": "string", "required": True, "description": "Character to split on"},
            {"name": "field", "type": "string", "required": False, "description": "Field to transform (for objects)"}
        ],
        "examples": {
            "basic": {"type": "split", "params": {"delimiter": ","}}
        },
        "extra_info": {"input_type": "string", "output_type": "array"}
    },
    {
        "name": "replace",
        "display_name": "Replace",
        "description": "Replace occurrences in string",
        "category": "string",
        "parameters": [
            {"name": "pattern", "type": "string", "required": True, "description": "Pattern to find"},
            {"name": "replacement", "type": "string", "required": True, "description": "Replacement string"},
            {"name": "field", "type": "string", "required": False, "description": "Field to transform (for objects)"}
        ],
        "examples": {
            "basic": {"type": "replace", "params": {"pattern": "_", "replacement": "-"}}
        },
        "extra_info": {"input_type": "string", "output_type": "string"}
    },
    {
        "name": "template",
        "display_name": "Template",
        "description": "Create string from template with {key} placeholders",
        "category": "string",
        "parameters": [
            {"name": "template", "type": "string", "required": True, "description": "Template string with {key} placeholders"}
        ],
        "examples": {
            "basic": {"type": "template", "params": {"template": "Hello, {name}!"}}
        },
        "extra_info": {"input_type": "object", "output_type": "string"}
    },
    {
        "name": "substring",
        "display_name": "Substring",
        "description": "Extract part of a string",
        "category": "string",
        "parameters": [
            {"name": "start", "type": "number", "required": True, "description": "Start index"},
            {"name": "end", "type": "number", "required": False, "description": "End index (exclusive)"},
            {"name": "field", "type": "string", "required": False, "description": "Field to transform (for objects)"}
        ],
        "examples": {
            "basic": {"type": "substring", "params": {"start": 0, "end": 10}}
        },
        "extra_info": {"input_type": "string", "output_type": "string"}
    },

    # Object Operations
    {
        "name": "pick",
        "display_name": "Pick",
        "description": "Select only specified keys from object",
        "category": "object",
        "parameters": [
            {"name": "keys", "type": "array", "required": True, "description": "List of keys to keep"}
        ],
        "examples": {
            "basic": {"type": "pick", "params": {"keys": ["id", "name", "email"]}}
        },
        "extra_info": {"input_type": "object", "output_type": "object"}
    },
    {
        "name": "omit",
        "display_name": "Omit",
        "description": "Remove specified keys from object",
        "category": "object",
        "parameters": [
            {"name": "keys", "type": "array", "required": True, "description": "List of keys to remove"}
        ],
        "examples": {
            "basic": {"type": "omit", "params": {"keys": ["password", "internal_id"]}}
        },
        "extra_info": {"input_type": "object", "output_type": "object"}
    },
    {
        "name": "rename",
        "display_name": "Rename",
        "description": "Rename object keys",
        "category": "object",
        "parameters": [
            {"name": "mapping", "type": "object", "required": True, "description": "Key mapping {old_name: new_name}"}
        ],
        "examples": {
            "basic": {"type": "rename", "params": {"mapping": {"first_name": "firstName", "last_name": "lastName"}}}
        },
        "extra_info": {"input_type": "object", "output_type": "object"}
    },
    {
        "name": "merge",
        "display_name": "Merge",
        "description": "Merge with another state value",
        "category": "object",
        "parameters": [
            {"name": "with", "type": "string", "required": True, "description": "State key to merge with (use $key format)"},
            {"name": "as_key", "type": "string", "required": False, "description": "If set, nest the merged value under this key"}
        ],
        "examples": {
            "basic": {"type": "merge", "params": {"with": "$other_data"}},
            "nested": {"type": "merge", "params": {"with": "$products", "as_key": "items"}}
        },
        "extra_info": {"input_type": "object", "output_type": "object"}
    },
    {
        "name": "flatten",
        "display_name": "Flatten",
        "description": "Flatten nested object to single level",
        "category": "object",
        "parameters": [
            {"name": "separator", "type": "string", "required": False, "default": ".", "description": "Key separator for nested paths"}
        ],
        "examples": {
            "basic": {"type": "flatten", "params": {"separator": "_"}}
        },
        "extra_info": {"input_type": "object", "output_type": "object"}
    },
    {
        "name": "nest",
        "display_name": "Nest",
        "description": "Wrap value under a key path",
        "category": "object",
        "parameters": [
            {"name": "path", "type": "string", "required": True, "description": "Dot notation path to nest under"}
        ],
        "examples": {
            "basic": {"type": "nest", "params": {"path": "data.user"}}
        },
        "extra_info": {"input_type": "any", "output_type": "object"}
    },
    {
        "name": "default",
        "display_name": "Default",
        "description": "Set default values for missing keys",
        "category": "object",
        "parameters": [
            {"name": "defaults", "type": "object", "required": True, "description": "Default values {key: default_value}"}
        ],
        "examples": {
            "basic": {"type": "default", "params": {"defaults": {"status": "pending", "count": 0}}}
        },
        "extra_info": {"input_type": "object", "output_type": "object"}
    },
    {
        "name": "set",
        "display_name": "Set",
        "description": "Set a specific key to a value",
        "category": "object",
        "parameters": [
            {"name": "key", "type": "string", "required": True, "description": "Key to set"},
            {"name": "value", "type": "any", "required": True, "description": "Value to set (use $key for state refs)"}
        ],
        "examples": {
            "basic": {"type": "set", "params": {"key": "status", "value": "completed"}}
        },
        "extra_info": {"input_type": "object", "output_type": "object"}
    },

    # Array Operations
    {
        "name": "map",
        "display_name": "Map",
        "description": "Apply operation to each array item",
        "category": "array",
        "parameters": [
            {"name": "operation", "type": "object", "required": True, "description": "Operation to apply to each item"}
        ],
        "examples": {
            "basic": {"type": "map", "params": {"operation": {"type": "pick", "params": {"keys": ["id", "name"]}}}}
        },
        "extra_info": {"input_type": "array", "output_type": "array"}
    },
    {
        "name": "filter",
        "display_name": "Filter",
        "description": "Filter array items by condition",
        "category": "array",
        "parameters": [
            {"name": "condition", "type": "object", "required": True, "description": "Filter condition {field, equals/not_equals/greater_than/less_than/in/not_in/not_null/is_null/exists}"}
        ],
        "examples": {
            "equals": {"type": "filter", "params": {"condition": {"field": "status", "equals": "active"}}},
            "not_null": {"type": "filter", "params": {"condition": {"field": "email", "not_null": True}}},
            "greater_than": {"type": "filter", "params": {"condition": {"field": "price", "greater_than": 100}}}
        },
        "extra_info": {"input_type": "array", "output_type": "array"}
    },
    {
        "name": "sort",
        "display_name": "Sort",
        "description": "Sort array by key",
        "category": "array",
        "parameters": [
            {"name": "key", "type": "string", "required": True, "description": "Key to sort by"},
            {"name": "reverse", "type": "boolean", "required": False, "default": False, "description": "Sort descending"}
        ],
        "examples": {
            "basic": {"type": "sort", "params": {"key": "date", "reverse": True}}
        },
        "extra_info": {"input_type": "array", "output_type": "array"}
    },
    {
        "name": "first",
        "display_name": "First",
        "description": "Get first item from array",
        "category": "array",
        "parameters": [],
        "examples": {
            "basic": {"type": "first"}
        },
        "extra_info": {"input_type": "array", "output_type": "any"}
    },
    {
        "name": "last",
        "display_name": "Last",
        "description": "Get last item from array",
        "category": "array",
        "parameters": [],
        "examples": {
            "basic": {"type": "last"}
        },
        "extra_info": {"input_type": "array", "output_type": "any"}
    },
    {
        "name": "count",
        "display_name": "Count",
        "description": "Count items in array",
        "category": "array",
        "parameters": [],
        "examples": {
            "basic": {"type": "count"}
        },
        "extra_info": {"input_type": "array", "output_type": "number"}
    },
    {
        "name": "sum",
        "display_name": "Sum",
        "description": "Sum numeric values in array",
        "category": "array",
        "parameters": [
            {"name": "key", "type": "string", "required": False, "description": "Key to sum (for array of objects)"}
        ],
        "examples": {
            "basic": {"type": "sum"},
            "with_key": {"type": "sum", "params": {"key": "amount"}}
        },
        "extra_info": {"input_type": "array", "output_type": "number"}
    },
    {
        "name": "avg",
        "display_name": "Average",
        "description": "Calculate average of numeric values",
        "category": "array",
        "parameters": [
            {"name": "key", "type": "string", "required": False, "description": "Key to average (for array of objects)"}
        ],
        "examples": {
            "basic": {"type": "avg"},
            "with_key": {"type": "avg", "params": {"key": "rating"}}
        },
        "extra_info": {"input_type": "array", "output_type": "number"}
    },
    {
        "name": "group_by",
        "display_name": "Group By",
        "description": "Group array items by key value",
        "category": "array",
        "parameters": [
            {"name": "key", "type": "string", "required": True, "description": "Key to group by"}
        ],
        "examples": {
            "basic": {"type": "group_by", "params": {"key": "category"}}
        },
        "extra_info": {"input_type": "array", "output_type": "object"}
    },
    {
        "name": "unique",
        "display_name": "Unique",
        "description": "Remove duplicate values from array",
        "category": "array",
        "parameters": [
            {"name": "key", "type": "string", "required": False, "description": "Key for uniqueness (for array of objects)"}
        ],
        "examples": {
            "basic": {"type": "unique"},
            "with_key": {"type": "unique", "params": {"key": "id"}}
        },
        "extra_info": {"input_type": "array", "output_type": "array"}
    },
    {
        "name": "reverse",
        "display_name": "Reverse",
        "description": "Reverse array order",
        "category": "array",
        "parameters": [],
        "examples": {
            "basic": {"type": "reverse"}
        },
        "extra_info": {"input_type": "array", "output_type": "array"}
    },
    {
        "name": "slice",
        "display_name": "Slice",
        "description": "Get subset of array by index range",
        "category": "array",
        "parameters": [
            {"name": "start", "type": "number", "required": False, "default": 0, "description": "Start index"},
            {"name": "end", "type": "number", "required": False, "description": "End index (exclusive)"}
        ],
        "examples": {
            "basic": {"type": "slice", "params": {"start": 0, "end": 5}}
        },
        "extra_info": {"input_type": "array", "output_type": "array"}
    },

    # Type Conversions
    {
        "name": "to_string",
        "display_name": "To String",
        "description": "Convert value to string",
        "category": "conversion",
        "parameters": [],
        "examples": {
            "basic": {"type": "to_string"}
        },
        "extra_info": {"input_type": "any", "output_type": "string"}
    },
    {
        "name": "to_number",
        "display_name": "To Number",
        "description": "Convert value to number",
        "category": "conversion",
        "parameters": [],
        "examples": {
            "basic": {"type": "to_number"}
        },
        "extra_info": {"input_type": "any", "output_type": "number"}
    },
    {
        "name": "to_boolean",
        "display_name": "To Boolean",
        "description": "Convert value to boolean",
        "category": "conversion",
        "parameters": [],
        "examples": {
            "basic": {"type": "to_boolean"}
        },
        "extra_info": {"input_type": "any", "output_type": "boolean"}
    },
    {
        "name": "to_array",
        "display_name": "To Array",
        "description": "Wrap value in array or convert iterable",
        "category": "conversion",
        "parameters": [],
        "examples": {
            "basic": {"type": "to_array"}
        },
        "extra_info": {"input_type": "any", "output_type": "array"}
    },
    {
        "name": "parse_json",
        "display_name": "Parse JSON",
        "description": "Parse JSON string to object/array",
        "category": "conversion",
        "parameters": [],
        "examples": {
            "basic": {"type": "parse_json"}
        },
        "extra_info": {"input_type": "string", "output_type": "any"}
    },
    {
        "name": "to_json",
        "display_name": "To JSON",
        "description": "Convert value to JSON string",
        "category": "conversion",
        "parameters": [
            {"name": "indent", "type": "number", "required": False, "description": "Indentation spaces for pretty print"}
        ],
        "examples": {
            "basic": {"type": "to_json"},
            "pretty": {"type": "to_json", "params": {"indent": 2}}
        },
        "extra_info": {"input_type": "any", "output_type": "string"}
    },

    # Date Operations
    {
        "name": "format_date",
        "display_name": "Format Date",
        "description": "Format date to string",
        "category": "date",
        "parameters": [
            {"name": "format", "type": "string", "required": True, "description": "Date format string (e.g., '%Y-%m-%d')"}
        ],
        "examples": {
            "basic": {"type": "format_date", "params": {"format": "%Y-%m-%d"}},
            "full": {"type": "format_date", "params": {"format": "%B %d, %Y at %H:%M"}}
        },
        "extra_info": {"input_type": "date", "output_type": "string"}
    },
    {
        "name": "parse_date",
        "display_name": "Parse Date",
        "description": "Parse string to date",
        "category": "date",
        "parameters": [
            {"name": "format", "type": "string", "required": False, "description": "Input date format string"}
        ],
        "examples": {
            "basic": {"type": "parse_date"},
            "custom": {"type": "parse_date", "params": {"format": "%d/%m/%Y"}}
        },
        "extra_info": {"input_type": "string", "output_type": "date"}
    },

    # Math Operations
    {
        "name": "math",
        "display_name": "Math",
        "description": "Perform arithmetic operation",
        "category": "math",
        "parameters": [
            {"name": "operation", "type": "select", "required": True, "options": ["add", "subtract", "multiply", "divide", "modulo", "power"], "description": "Math operation"},
            {"name": "value", "type": "number", "required": True, "description": "Second operand value"}
        ],
        "examples": {
            "add": {"type": "math", "params": {"operation": "add", "value": 10}},
            "multiply": {"type": "math", "params": {"operation": "multiply", "value": 2}}
        },
        "extra_info": {"input_type": "number", "output_type": "number"}
    },
    {
        "name": "round",
        "display_name": "Round",
        "description": "Round number to specified decimals",
        "category": "math",
        "parameters": [
            {"name": "decimals", "type": "number", "required": False, "default": 0, "description": "Number of decimal places"}
        ],
        "examples": {
            "basic": {"type": "round"},
            "decimals": {"type": "round", "params": {"decimals": 2}}
        },
        "extra_info": {"input_type": "number", "output_type": "number"}
    },
    {
        "name": "abs",
        "display_name": "Absolute",
        "description": "Get absolute value",
        "category": "math",
        "parameters": [],
        "examples": {
            "basic": {"type": "abs"}
        },
        "extra_info": {"input_type": "number", "output_type": "number"}
    },
    {
        "name": "min",
        "display_name": "Minimum",
        "description": "Get minimum value from array",
        "category": "math",
        "parameters": [
            {"name": "key", "type": "string", "required": False, "description": "Key to compare (for array of objects)"}
        ],
        "examples": {
            "basic": {"type": "min"},
            "with_key": {"type": "min", "params": {"key": "price"}}
        },
        "extra_info": {"input_type": "array", "output_type": "number"}
    },
    {
        "name": "max",
        "display_name": "Maximum",
        "description": "Get maximum value from array",
        "category": "math",
        "parameters": [
            {"name": "key", "type": "string", "required": False, "description": "Key to compare (for array of objects)"}
        ],
        "examples": {
            "basic": {"type": "max"},
            "with_key": {"type": "max", "params": {"key": "price"}}
        },
        "extra_info": {"input_type": "array", "output_type": "number"}
    },
]


async def sync_workflow_builder_details():
    """
    Sync workflow builder details from code to database.

    This is a recurring migration that runs on every deployment.
    Uses TRUNCATE & RELOAD strategy for clean sync.
    """
    startup_log.debug("Local schema initialization step")

    records_synced = 0

    async with AsyncSessionLocal() as db:
        # Clear existing records (TRUNCATE strategy)
        await db.execute(delete(WorkflowBuilderDetail))

        # 1. Sync Functions from registry
        try:
            from app.services.functions.registry import function_registry

            for func in function_registry._functions.values():
                record = WorkflowBuilderDetail(
                    node_type="function",
                    name=func.name,
                    display_name=func.display_name,
                    description=func.description,
                    category=func.category,
                    parameters=[p.model_dump() for p in func.parameters],
                    examples=None,  # Functions don't have predefined examples
                    extra_info=None,
                    created_at=datetime.utcnow(),
                    updated_at=datetime.utcnow()
                )
                db.add(record)
                records_synced += 1

            startup_log.debug("Local schema initialization step")
        except Exception as e:
            startup_log.warning("Local schema initialization step")

        # 2. Sync Transformer Operations
        try:
            for op in TRANSFORMER_OPERATIONS:
                record = WorkflowBuilderDetail(
                    node_type="transformer",
                    name=op["name"],
                    display_name=op["display_name"],
                    description=op["description"],
                    category=op["category"],
                    parameters=op.get("parameters"),
                    examples=op.get("examples"),
                    extra_info=op.get("extra_info"),
                    created_at=datetime.utcnow(),
                    updated_at=datetime.utcnow()
                )
                db.add(record)
                records_synced += 1

            startup_log.debug("Local schema initialization step")
        except Exception as e:
            startup_log.warning("Local schema initialization step")

        await db.commit()

    # Invalidate Redis cache after sync
    try:
        from app.core.redis_client import redis_client
        deleted = await redis_client.invalidate_workflow_builder_cache()
        if deleted > 0:
            startup_log.debug("Local schema initialization step")
    except Exception as e:
        startup_log.warning("Local schema initialization step")

    startup_log.debug("Local schema initialization step")


if __name__ == "__main__":
    import asyncio
    asyncio.run(sync_workflow_builder_details())
