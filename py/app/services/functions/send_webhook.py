"""
Send Webhook Function - Send webhook notifications to external services.

Specialized for webhook delivery with signing, retries, and
standardized payload formatting.
"""

import hashlib
import hmac
import httpx

from ..http_egress import EgressBlocked, GuardedTransport
import json
import logging
import time
import uuid
from typing import Any, Dict, List, Optional

from .base import (
    BaseFunction,
    FunctionResult,
    ParameterDefinition,
    ParameterType,
)

logger = logging.getLogger(__name__)


class SendWebhookFunction(BaseFunction):
    """
    Send webhook notifications to external services.

    Features:
    - Automatic payload signing (HMAC-SHA256)
    - Configurable retry logic
    - Standard webhook headers (X-Webhook-ID, X-Webhook-Timestamp)
    - Support for various payload formats
    """

    name = "send_webhook"
    display_name = "Send Webhook"
    description = "Send webhook notifications with signing and retry support"
    category = "integration"

    @property
    def parameters(self) -> List[ParameterDefinition]:
        return [
            ParameterDefinition(
                name="url",
                type=ParameterType.STRING,
                description="Webhook endpoint URL",
                required=True,
                placeholder="https://example.com/webhook"
            ),
            ParameterDefinition(
                name="event_type",
                type=ParameterType.STRING,
                description="Event type identifier (e.g., 'order.created')",
                required=True,
                placeholder="workflow.completed"
            ),
            ParameterDefinition(
                name="payload",
                type=ParameterType.OBJECT,
                description="Webhook payload data (or leave empty to use inputs)",
                required=False,
                default=None
            ),
            ParameterDefinition(
                name="signing_secret",
                type=ParameterType.STRING,
                description="Secret key for HMAC-SHA256 signature",
                required=False
            ),
            ParameterDefinition(
                name="headers",
                type=ParameterType.OBJECT,
                description="Additional custom headers",
                required=False,
                default={}
            ),
            ParameterDefinition(
                name="timeout",
                type=ParameterType.NUMBER,
                description="Request timeout in seconds",
                required=False,
                default=30
            ),
            ParameterDefinition(
                name="retry_count",
                type=ParameterType.NUMBER,
                description="Number of retry attempts on failure (0-5)",
                required=False,
                default=3
            ),
            ParameterDefinition(
                name="retry_delay",
                type=ParameterType.NUMBER,
                description="Delay between retries in seconds",
                required=False,
                default=1
            ),
            ParameterDefinition(
                name="include_metadata",
                type=ParameterType.BOOLEAN,
                description="Include webhook metadata (id, timestamp, event_type) in payload",
                required=False,
                default=True
            ),
        ]

    async def execute(
        self,
        inputs: Dict[str, Any],
        params: Dict[str, Any]
    ) -> FunctionResult:
        """Execute webhook delivery"""

        # Validate required parameters
        validation_error = self.validate_params(params)
        if validation_error:
            return FunctionResult(success=False, error=validation_error)

        # Extract parameters
        url = self.get_param(params, "url")
        event_type = self.get_param(params, "event_type")
        payload = self.get_param(params, "payload")
        signing_secret = self.get_param(params, "signing_secret")
        custom_headers = self.get_param(params, "headers", {})
        timeout = self.get_param(params, "timeout", 30)
        retry_count = min(self.get_param(params, "retry_count", 3), 5)  # Max 5 retries
        retry_delay = self.get_param(params, "retry_delay", 1)
        include_metadata = self.get_param(params, "include_metadata", True)

        # Generate webhook metadata
        webhook_id = str(uuid.uuid4())
        timestamp = int(time.time())

        # Build payload
        if payload is None:
            payload = inputs

        # Template payload with inputs
        payload = self._template_dict(payload, inputs)

        # Wrap with metadata if requested
        if include_metadata:
            full_payload = {
                "webhook_id": webhook_id,
                "event_type": event_type,
                "timestamp": timestamp,
                "data": payload
            }
        else:
            full_payload = payload

        # Serialize payload
        payload_json = json.dumps(full_payload, default=str, ensure_ascii=False)

        # Build headers
        headers = {
            "Content-Type": "application/json",
            "X-Webhook-ID": webhook_id,
            "X-Webhook-Timestamp": str(timestamp),
            "X-Webhook-Event": event_type,
            **custom_headers
        }

        # Add signature if secret provided
        if signing_secret:
            signature = self._generate_signature(
                payload_json,
                signing_secret,
                timestamp
            )
            headers["X-Webhook-Signature"] = signature

        # Attempt delivery with retries
        last_error = None
        attempts = []

        for attempt in range(retry_count + 1):
            attempt_start = time.time()

            try:
                async with httpx.AsyncClient(
                    timeout=timeout, transport=GuardedTransport(), trust_env=False
                ) as client:
                    response = await client.post(
                        url,
                        content=payload_json,
                        headers=headers
                    )

                    elapsed_ms = (time.time() - attempt_start) * 1000

                    attempt_info = {
                        "attempt": attempt + 1,
                        "status_code": response.status_code,
                        "elapsed_ms": elapsed_ms
                    }
                    attempts.append(attempt_info)

                    # Success (2xx status)
                    if 200 <= response.status_code < 300:
                        try:
                            response_data = response.json()
                        except Exception:
                            response_data = response.text

                        return FunctionResult(
                            success=True,
                            data={
                                "webhook_id": webhook_id,
                                "status_code": response.status_code,
                                "response": response_data,
                                "attempts": attempts,
                                "delivered_at": timestamp
                            },
                            metadata={
                                "event_type": event_type,
                                "url": url,
                                "total_attempts": len(attempts)
                            }
                        )

                    # Retriable error (5xx)
                    if response.status_code >= 500:
                        last_error = f"HTTP {response.status_code}"
                        if attempt < retry_count:
                            await self._wait_with_backoff(retry_delay, attempt)
                            continue

                    # Non-retriable error (4xx)
                    return FunctionResult(
                        success=False,
                        error=f"Webhook delivery failed: HTTP {response.status_code}",
                        data={
                            "webhook_id": webhook_id,
                            "status_code": response.status_code,
                            "response": response.text[:500],
                            "attempts": attempts
                        }
                    )

            except EgressBlocked as e:
                # Not retried: a refused destination will be refused identically every time, and
                # retrying it only multiplies the log noise from what is a configuration mistake.
                return FunctionResult(
                    success=False, error=str(e),
                    metadata={"url": url, "blocked": True},
                )
            except httpx.TimeoutException:
                elapsed_ms = (time.time() - attempt_start) * 1000
                attempts.append({
                    "attempt": attempt + 1,
                    "error": "timeout",
                    "elapsed_ms": elapsed_ms
                })
                last_error = "Request timeout"
                if attempt < retry_count:
                    await self._wait_with_backoff(retry_delay, attempt)
                    continue

            except httpx.RequestError as e:
                elapsed_ms = (time.time() - attempt_start) * 1000
                attempts.append({
                    "attempt": attempt + 1,
                    "error": str(e),
                    "elapsed_ms": elapsed_ms
                })
                last_error = str(e)
                if attempt < retry_count:
                    await self._wait_with_backoff(retry_delay, attempt)
                    continue

            except Exception as e:
                logger.error(f"Webhook delivery failed: {e}")
                last_error = str(e)
                break

        # All retries exhausted
        return FunctionResult(
            success=False,
            error=f"Webhook delivery failed after {len(attempts)} attempts: {last_error}",
            data={
                "webhook_id": webhook_id,
                "attempts": attempts
            },
            metadata={
                "event_type": event_type,
                "url": url
            }
        )

    def _generate_signature(
        self,
        payload: str,
        secret: str,
        timestamp: int
    ) -> str:
        """Generate HMAC-SHA256 signature for webhook payload"""
        # Create signed payload: timestamp.payload
        signed_payload = f"{timestamp}.{payload}"

        # Generate HMAC
        signature = hmac.new(
            secret.encode("utf-8"),
            signed_payload.encode("utf-8"),
            hashlib.sha256
        ).hexdigest()

        return f"sha256={signature}"

    async def _wait_with_backoff(self, base_delay: float, attempt: int) -> None:
        """Wait with exponential backoff"""
        import asyncio
        delay = base_delay * (2 ** attempt)  # Exponential backoff
        await asyncio.sleep(min(delay, 30))  # Cap at 30 seconds

    def _template_dict(self, obj: Any, inputs: Dict[str, Any]) -> Any:
        """Recursively template dictionary values with inputs"""
        if isinstance(obj, str):
            return self._template_string(obj, inputs)
        elif isinstance(obj, dict):
            return {k: self._template_dict(v, inputs) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [self._template_dict(item, inputs) for item in obj]
        return obj

    def _template_string(self, template: str, inputs: Dict[str, Any]) -> str:
        """Replace {key} placeholders with input values"""
        if not template or not inputs:
            return template

        result = template
        for key, value in inputs.items():
            placeholder = f"{{{key}}}"
            if placeholder in result:
                result = result.replace(placeholder, str(value))
        return result
