"""Check workflow dependencies against the workspace credential inventory."""
import logging
from typing import Any, Dict, List, Union

from ...models.workflow_schemas import WorkflowDefinition

logger = logging.getLogger(__name__)


def _collect_tool_refs(workflow: WorkflowDefinition) -> List[Dict[str, Any]]:
    """Collect tool and language model connections from enabled nodes."""
    refs: List[Dict[str, Any]] = []
    for node in workflow.nodes:
        if not getattr(node, "enabled", True):
            continue
        tools = []
        if getattr(node, "tool_config", None) and node.tool_config.tool:
            tools.append(node.tool_config.tool)
        if getattr(node, "agent_config", None) and node.agent_config.tools:
            tools.extend(node.agent_config.tools)
        for field in ("llm_config", "agent_config", "llm_router_config",
                      "conditional_config", "evaluator_config"):
            model = getattr(getattr(node, field, None), "llm", None)
            if model:
                tools.append(model)
        for t in tools:
            iname = getattr(t, "integration_name", None)
            if iname:
                refs.append({
                    "integration_name": iname,
                    "node_id": node.id,
                    "node_name": node.name or node.id,
                    "credential_id_requested": getattr(t, "credential_id", None),
                })
    return refs


async def find_missing_credentials(
    workflow: Union[WorkflowDefinition, dict],
    organization_id: str,
    db: Any,
) -> List[Dict[str, Any]]:
    """Integrations this workflow's tool and model nodes need that the org lacks.

    Returns one entry per genuinely-missing integration:
      {
        "integration_name": str,
        "auth_options": [...auth_schemas...],   # how the user can add it
        "nodes": [{"node_id", "node_name"}],    # where it is used
        "credential_ids_requested": [...],      # any placeholder cred_ids on the refs
      }

    """
    wf = workflow if isinstance(workflow, WorkflowDefinition) else WorkflowDefinition(**workflow)

    refs = _collect_tool_refs(wf)
    if not refs:
        return []

    # Org inventory — one query, indexed by integration_name.
    from ..credential_service import CredentialService
    creds = await CredentialService(db).list_credentials(organization_id=organization_id)
    have = {c.get("integration_name") for c in creds if c.get("integration_name")}

    from ..integration_loader import get_integration_loader
    loader = get_integration_loader()

    missing: Dict[str, Dict[str, Any]] = {}

    for ref in refs:
        iname = ref["integration_name"]
        if iname in have:
            continue
        if iname not in missing:
            try:
                schemas = await loader.get_auth_schemas(iname)
            except Exception as exc:  # unknown integration / loader miss — flag with no options
                logger.warning("preflight: get_auth_schemas(%s) failed: %s", iname, exc)
                schemas = []
            missing[iname] = {
                "integration_name": iname,
                "auth_options": schemas,
                "nodes": [],
                "credential_ids_requested": [],
            }
        entry = missing[iname]
        entry["nodes"].append({"node_id": ref["node_id"], "node_name": ref["node_name"]})
        if ref["credential_id_requested"]:
            entry["credential_ids_requested"].append(ref["credential_id_requested"])

    return list(missing.values())
