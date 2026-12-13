"""Record local usage metadata without saving provider responses or credentials."""
import uuid
from datetime import datetime
from typing import Any, Dict, Optional
from sqlalchemy import select
from app.models.credential import CredentialUsageLog, OrganizationIntegrationCredential


class UsageService:
    def __init__(self, db):
        self.db = db

    async def record_usage(
        self,
        user_id: Optional[str],
        organization_id: str,
        credential_id: uuid.UUID,
        integration_name: str,
        integration_type: str,
        service_name: str,
        auth_type: str,
        input_tokens: Optional[int] = None,
        output_tokens: Optional[int] = None,
        cache_read_tokens: Optional[int] = None,
        cache_write_tokens: Optional[int] = None,
        execution_duration_ms: Optional[int] = None,
        success: bool = True,
        error_message: Optional[str] = None,
        composer_chat_id: Optional[str] = None,
        run_id: Optional[str] = None,
        workflow_id: Optional[str] = None,
        mcp_request_identity: Any = None,
    ) -> None:
        try:
            credential_result = await self.db.execute(
                select(OrganizationIntegrationCredential).where(
                    OrganizationIntegrationCredential.credential_id == credential_id,
                    OrganizationIntegrationCredential.organization_id == uuid.UUID(organization_id)
                )
            )
            credential = credential_result.scalar_one_or_none()
            if credential is None:
                return

            now = datetime.utcnow()
            resolved_user_id = (
                str(mcp_request_identity.delegated_actor_user_id)
                if mcp_request_identity is not None
                and mcp_request_identity.delegated_actor_user_id
                else user_id
            )
            mcp_values = (
                mcp_request_identity.persistence_values()
                if mcp_request_identity is not None
                else {}
            )
            usage_log = CredentialUsageLog(
                id=uuid.uuid4(),
                credential_id=credential_id,
                organization_id=uuid.UUID(organization_id),
                user_id=uuid.UUID(resolved_user_id) if resolved_user_id else None,
                integration_name=integration_name,
                integration_type=integration_type,
                auth_type=auth_type,
                credential_display_name=None,
                service_name=service_name,
                month_offset=now.year * 12 + now.month,
                prompt_tokens=input_tokens,
                completion_tokens=output_tokens,
                total_tokens=(input_tokens + output_tokens) if (input_tokens is not None and output_tokens is not None) else None,
                cache_read_tokens=cache_read_tokens,
                cache_write_tokens=cache_write_tokens,
                # Execution metadata
                success=success,
                error_message=None if success else "Provider request failed",
                executed_at=datetime.utcnow(),
                execution_duration_ms=execution_duration_ms,
                composer_chat_id=composer_chat_id,
                run_id=run_id,
                workflow_id=workflow_id,
                **mcp_values,
            )

            self.db.add(usage_log)

            await self.db.commit()
        except Exception:
            await self.db.rollback()
            raise
