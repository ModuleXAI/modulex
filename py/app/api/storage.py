"""Authorize each download and apply one content policy to all file sizes."""
from typing import Dict, Tuple
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.core.auth import AuthResult, organization_membership_required
from app.services.knowledge.storage_service import get_files_storage_backend
from app.services.storage.file_service import FileService, FileValidationError
from app.core.database import get_db
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/storage", tags=["storage"])


_INLINE_TYPES = {
    "image/png", "image/jpeg", "image/gif", "image/webp", "image/avif", "image/bmp",
    "audio/wav", "audio/mpeg", "audio/ogg", "audio/mp4", "audio/webm",
    "video/mp4", "video/ogg", "video/webm", "application/pdf", "text/plain",
    "application/json", "text/markdown", "text/csv", "text/tab-separated-values",
}
_HTML_TYPES = {"text/html", "application/xhtml+xml"}
_SVG_TYPE = "image/svg+xml"
_SVG_CSP = "default-src 'none'; style-src 'unsafe-inline'; sandbox"


def _content_disposition(disposition: str, filename: str) -> str:
    """Build a Content-Disposition value that survives a non-ASCII display name (RFC 5987/6266).

    HTTP header values are encoded as Latin-1, so a name carrying anything outside it — 'ı'
    (U+0131) in a Turkish filename, an emoji, a CJK character — raises UnicodeEncodeError when the
    response is constructed and turns a perfectly good file into a 500. The two-parameter form is
    the standard way out: ``filename`` carries a lossy ASCII fallback for ancient clients, and
    ``filename*`` carries the real UTF-8 name percent-encoded, which every current browser prefers.

    Control characters are dropped from the fallback because ``original_name`` is client-supplied:
    a CR/LF in the ASCII half would be a response-header injection. Quotes and BACKSLASHES go too —
    a backslash is the quoted-pair escape, so a name ending in one escapes the closing quote and
    swallows the ``filename*`` parameter this function exists to deliver. The ``filename*`` half
    needs no such guard: percent-encoding already neutralizes everything.
    """
    ascii_fallback = "".join(
        c for c in filename.encode("ascii", "ignore").decode("ascii")
        if c.isprintable() and c not in '"\\'
    ) or "download"
    return (
        f"{disposition}; filename=\"{ascii_fallback}\"; "
        f"filename*=UTF-8''{quote(filename, safe='')}"
    )


def _neutralize(content_type: str, filename: str) -> Tuple[str, Dict[str, str]]:
    """Allow inline previews only for known formats and sandbox inline vector images."""
    declared = (content_type or "").split(";")[0].strip().lower()
    headers = {
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store",
        "Cross-Origin-Resource-Policy": "same-origin",
    }

    if declared in _HTML_TYPES:
        headers["Content-Disposition"] = _content_disposition("attachment", filename)
        return "text/plain; charset=utf-8", headers

    if declared != _SVG_TYPE and declared not in _INLINE_TYPES:
        headers["Content-Disposition"] = _content_disposition("attachment", filename)
        return "application/octet-stream", headers

    if declared == _SVG_TYPE:
        headers["Content-Security-Policy"] = _SVG_CSP
        headers["Content-Disposition"] = _content_disposition("inline", filename)
        return _SVG_TYPE, headers

    headers["Content-Disposition"] = _content_disposition("inline", filename)
    return declared, headers


@router.get("/serve/{key:path}")
async def serve_object(
    key: str,
    current_user: AuthResult = Depends(organization_membership_required),
    db: AsyncSession = Depends(get_db),
):
    """Only an active workspace member can download a registered file."""
    organization_id = current_user.current_organization_id
    if not organization_id:
        raise HTTPException(status_code=400, detail="Organization context is required")
    organization_id = str(organization_id)

    service = FileService(db)

    # (1) TENANCY: the key must live under this org's server-minted prefix.
    try:
        normalized_key = service._assert_org_owns_key(organization_id, key)
    except FileValidationError:
        # Do not distinguish "another org's key" from "no such file".
        raise HTTPException(status_code=404, detail="File not found")

    # (2) EXISTENCE, ORG-PINNED: a live metadata row for this org must own the key.
    row = await service._get_live_by_key(organization_id, normalized_key)
    if row is None:
        raise HTTPException(status_code=404, detail="File not found")

    backend = get_files_storage_backend()
    content_type, headers = _neutralize(row.content_type or "", row.original_name)
    stream = backend.chunks(normalized_key)
    try:
        first = await anext(stream, b"")
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="File not found") from None

    async def body():
        try:
            yield first
            async for chunk in stream:
                yield chunk
        finally:
            await stream.aclose()

    return StreamingResponse(body(), media_type=content_type, headers=headers)
