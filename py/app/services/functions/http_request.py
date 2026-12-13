"""
HTTP Request Function - Make HTTP requests to external APIs.

Supports GET, POST, PUT, PATCH, DELETE methods with configurable
headers, body, timeout, and authentication.
"""

import ast
import json
import httpx

from ..http_egress import EgressBlocked, GuardedTransport
import logging
from typing import Any, Dict, List, Optional

from .base import (
    BaseFunction,
    FunctionResult,
    ParameterDefinition,
    ParameterType,
)

logger = logging.getLogger(__name__)


class HttpRequestFunction(BaseFunction):
    """
    Make HTTP requests to external APIs.

    Supports various HTTP methods, custom headers, JSON/form bodies,
    and basic authentication options.
    """

    name = "http_request"
    display_name = "HTTP Request"
    description = "Make HTTP requests to external APIs (GET, POST, PUT, PATCH, DELETE)"
    category = "integration"

    @property
    def parameters(self) -> List[ParameterDefinition]:
        return [
            ParameterDefinition(
                name="url",
                type=ParameterType.STRING,
                description="The URL to send the request to",
                required=True,
                placeholder="https://api.example.com/endpoint"
            ),
            ParameterDefinition(
                name="method",
                type=ParameterType.SELECT,
                description="HTTP method",
                required=True,
                default="GET",
                options=["GET", "POST", "PUT", "PATCH", "DELETE"]
            ),
            ParameterDefinition(
                name="headers",
                type=ParameterType.OBJECT,
                description="Custom headers to include in the request",
                required=False,
                default={},
                placeholder='{"Authorization": "Bearer token"}'
            ),
            ParameterDefinition(
                name="body",
                type=ParameterType.OBJECT,
                description="Request body (for POST, PUT, PATCH). Use {key} to reference input values.",
                required=False,
                default=None
            ),
            ParameterDefinition(
                name="use_inputs_as_body",
                type=ParameterType.BOOLEAN,
                description="If true, use all inputs directly as request body (ignores body param)",
                required=False,
                default=False
            ),
            ParameterDefinition(
                name="body_type",
                type=ParameterType.SELECT,
                description="Content type for request body",
                required=False,
                default="json",
                options=["json", "form", "text"]
            ),
            ParameterDefinition(
                name="timeout",
                type=ParameterType.NUMBER,
                description="Request timeout in seconds",
                required=False,
                default=30
            ),
            ParameterDefinition(
                name="auth_type",
                type=ParameterType.SELECT,
                description="Authentication type",
                required=False,
                default="none",
                options=["none", "bearer", "basic", "api_key"]
            ),
            ParameterDefinition(
                name="auth_value",
                type=ParameterType.STRING,
                description="Authentication value (token, password, or API key)",
                required=False
            ),
            ParameterDefinition(
                name="auth_username",
                type=ParameterType.STRING,
                description="Username for basic auth",
                required=False
            ),
            ParameterDefinition(
                name="api_key_header",
                type=ParameterType.STRING,
                description="Header name for API key (default: X-API-Key)",
                required=False,
                default="X-API-Key"
            ),
            ParameterDefinition(
                name="follow_redirects",
                type=ParameterType.BOOLEAN,
                description="Follow HTTP redirects",
                required=False,
                default=True
            ),
            ParameterDefinition(
                name="verify_ssl",
                type=ParameterType.BOOLEAN,
                description="Verify SSL certificates",
                required=False,
                default=True
            ),
        ]

    async def execute(
        self,
        inputs: Dict[str, Any],
        params: Dict[str, Any]
    ) -> FunctionResult:
        """Execute HTTP request"""

        # Validate required parameters
        validation_error = self.validate_params(params)
        if validation_error:
            return FunctionResult(success=False, error=validation_error)

        # Extract parameters
        url = self.get_param(params, "url")
        method = self.get_param(params, "method", "GET").upper()
        headers = self.get_param(params, "headers", {})
        body = self.get_param(params, "body")
        body_type = self.get_param(params, "body_type", "json")
        timeout = self.get_param(params, "timeout", 30)
        auth_type = self.get_param(params, "auth_type", "none")
        auth_value = self.get_param(params, "auth_value")
        auth_username = self.get_param(params, "auth_username")
        api_key_header = self.get_param(params, "api_key_header", "X-API-Key")
        follow_redirects = self.get_param(params, "follow_redirects", True)
        verify_ssl = self.get_param(params, "verify_ssl", True)

        # Build headers with authentication
        # Handle headers that may come as string (from frontend JSON input)
        if isinstance(headers, str):
            try:
                # Try parsing as JSON first (double quotes)
                headers = json.loads(headers)
            except json.JSONDecodeError:
                try:
                    # Try Python literal eval (handles single quotes)
                    headers = ast.literal_eval(headers)
                except (ValueError, SyntaxError):
                    headers = {}
        request_headers = dict(headers) if headers else {}

        if auth_type == "bearer" and auth_value:
            request_headers["Authorization"] = f"Bearer {auth_value}"
        elif auth_type == "api_key" and auth_value:
            request_headers[api_key_header] = auth_value

        # Prepare auth tuple for basic auth
        auth = None
        if auth_type == "basic" and auth_username and auth_value:
            auth = (auth_username, auth_value)

        # Template URL and body with inputs
        url = self._template_string(url, inputs)

        # Handle body: if None or "use_inputs", use inputs directly
        use_inputs_as_body = self.get_param(params, "use_inputs_as_body", False)

        # Parse body if it's a string (from frontend JSON input)
        if isinstance(body, str) and body.strip():
            try:
                body = json.loads(body)
            except json.JSONDecodeError:
                try:
                    body = ast.literal_eval(body)
                except (ValueError, SyntaxError):
                    pass  # Keep as string for text body type

        if use_inputs_as_body or body is None:
            body = inputs
        elif isinstance(body, dict):
            body = self._template_dict_smart(body, inputs)

        try:
            async with httpx.AsyncClient(
                timeout=timeout,
                follow_redirects=follow_redirects,
                transport=GuardedTransport(verify=verify_ssl), trust_env=False,
            ) as client:
                # Prepare request kwargs
                request_kwargs = {
                    "method": method,
                    "url": url,
                    "headers": request_headers,
                }

                if auth:
                    request_kwargs["auth"] = auth

                # Add body based on type
                if body and method in ("POST", "PUT", "PATCH"):
                    if body_type == "json":
                        request_kwargs["json"] = body
                    elif body_type == "form":
                        request_kwargs["data"] = body
                    elif body_type == "text":
                        request_kwargs["content"] = str(body)

                # Make request
                response = await client.request(**request_kwargs)

                # Parse response
                try:
                    response_data = response.json()
                except Exception:
                    response_data = response.text

                result_data = {
                    "status_code": response.status_code,
                    "headers": dict(response.headers),
                    "body": response_data,
                    "url": str(response.url),
                }

                # Check if request was successful (2xx status)
                is_success = 200 <= response.status_code < 300

                return FunctionResult(
                    success=is_success,
                    data=result_data,
                    error=None if is_success else f"HTTP {response.status_code}",
                    metadata={
                        "method": method,
                        "elapsed_ms": response.elapsed.total_seconds() * 1000
                    }
                )

        except EgressBlocked as e:
            # Named separately so the author reads a refusal rather than "unexpected error", which
            # is what the catch-all below would have made of it. The message says which class of
            # destination was refused and never the resolved address — a probe must not learn our
            # internal topology from an error string.
            return FunctionResult(
                success=False,
                error=str(e),
                metadata={"url": url, "method": method, "blocked": True}
            )
        except httpx.TimeoutException:
            return FunctionResult(
                success=False,
                error=f"Request timeout after {timeout} seconds",
                metadata={"url": url, "method": method}
            )
        except httpx.RequestError as e:
            return FunctionResult(
                success=False,
                error=f"Request failed: {str(e)}",
                metadata={"url": url, "method": method}
            )
        except Exception as e:
            logger.error(f"HTTP request failed: {e}")
            return FunctionResult(
                success=False,
                error=f"Unexpected error: {str(e)}",
                metadata={"url": url, "method": method}
            )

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

    def _template_dict(self, obj: Dict, inputs: Dict[str, Any]) -> Dict:
        """Recursively template dictionary values"""
        result = {}
        for key, value in obj.items():
            if isinstance(value, str):
                result[key] = self._template_string(value, inputs)
            elif isinstance(value, dict):
                result[key] = self._template_dict(value, inputs)
            elif isinstance(value, list):
                result[key] = [
                    self._template_string(v, inputs) if isinstance(v, str)
                    else self._template_dict(v, inputs) if isinstance(v, dict)
                    else v
                    for v in value
                ]
            else:
                result[key] = value
        return result

    def _template_dict_smart(self, obj: Dict, inputs: Dict[str, Any]) -> Dict:
        """
        Recursively template dictionary values with smart object handling.

        If a value is exactly "{key}" and the input value is a dict/list,
        use it directly instead of converting to string.
        """
        import re
        result = {}
        for key, value in obj.items():
            if isinstance(value, str):
                # Check if it's a single placeholder like "{analysis_result}"
                match = re.match(r'^\{(\w+)\}$', value.strip())
                if match:
                    input_key = match.group(1)
                    if input_key in inputs:
                        # Use the value directly (preserves dict/list)
                        result[key] = inputs[input_key]
                    else:
                        result[key] = value
                else:
                    # Regular string templating
                    result[key] = self._template_string(value, inputs)
            elif isinstance(value, dict):
                result[key] = self._template_dict_smart(value, inputs)
            elif isinstance(value, list):
                result[key] = [
                    self._template_value_smart(v, inputs) for v in value
                ]
            else:
                result[key] = value
        return result

    def _template_value_smart(self, value: Any, inputs: Dict[str, Any]) -> Any:
        """Smart template a single value"""
        import re
        if isinstance(value, str):
            match = re.match(r'^\{(\w+)\}$', value.strip())
            if match:
                input_key = match.group(1)
                if input_key in inputs:
                    return inputs[input_key]
            return self._template_string(value, inputs)
        elif isinstance(value, dict):
            return self._template_dict_smart(value, inputs)
        return value
