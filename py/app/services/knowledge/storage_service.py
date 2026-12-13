"""Private file and document storage on a local disk or in the installation database."""
import os
import hashlib
import aiofiles
import aiofiles.os
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional, BinaryIO
import logging


logger = logging.getLogger(__name__)


class StorageBackend(ABC):
    """Abstract base class for storage backends."""

    @abstractmethod
    async def upload(
        self,
        file_content: bytes,
        path: str,
        content_type: Optional[str] = None
    ) -> str:
        """
        Upload a file to storage.

        Args:
            file_content: File content as bytes
            path: Relative path within storage (e.g., "org_123/kb_456/doc.pdf")
            content_type: Optional MIME type

        Returns:
            Full storage path/URL for later retrieval
        """
        pass

    @abstractmethod
    async def upload_stream(
        self,
        file_stream: BinaryIO,
        path: str,
        content_type: Optional[str] = None
    ) -> str:
        """
        Upload a file from a stream.

        Args:
            file_stream: File-like object to read from
            path: Relative path within storage
            content_type: Optional MIME type

        Returns:
            Full storage path/URL
        """
        pass

    @abstractmethod
    async def download(self, path: str) -> bytes:
        """
        Download a file from storage.

        Args:
            path: Storage path returned from upload

        Returns:
            File content as bytes

        Raises:
            FileNotFoundError: If file doesn't exist
        """
        pass

    @abstractmethod
    async def delete(self, path: str) -> bool:
        """
        Delete a file from storage.

        Args:
            path: Storage path

        Returns:
            True if deleted, False if not found
        """
        pass

    @abstractmethod
    async def exists(self, path: str) -> bool:
        """
        Check if a file exists.

        Args:
            path: Storage path

        Returns:
            True if exists, False otherwise
        """
        pass

    @abstractmethod
    async def get_url(self, path: str, expiry_hours: int = 1) -> str:
        """
        Get a URL for accessing the file.

        Args:
            path: Storage path
            expiry_hours: URL expiry time (for signed URLs)

        Returns:
            URL string
        """
        pass

    @abstractmethod
    async def upload_once(self, chunks, path: str, size: int) -> None:
        """Accept an exact-length stream without overwriting an existing object."""

    async def discard_partial(self, path: str) -> None:
        """Clean up a partial write when the process ended before upload_once returned."""

    async def get_blob_properties(self, path: str) -> Optional[dict]:
        """
        Read AUTHORITATIVE object metadata after a client-side upload.

        Used by register/finalize to verify the object landed and to trust the
        server-side size (never the client-reported one).

        Returns:
            {"size": int, "content_type": str|None, "content_md5": str|None} or
            None if the object does not exist.
        """
        raise NotImplementedError("get_blob_properties is not supported by this storage backend")

    @abstractmethod
    async def chunks(self, path: str, limit: int = 1024 * 1024):
        """Read one authorized object in bounded chunks."""
        raise NotImplementedError

    def persisted_path(self, key: str) -> str:
        """
        Scheme-qualified path to persist for a blob KEY that was uploaded out-of-band
        (i.e. via a direct client PUT, not through ``upload()``). Mirrors what ``upload()``
        returns so the worker's ``download()`` can resolve it identically.
        """
        return key

    @staticmethod
    def compute_hash(content: bytes) -> str:
        """Compute SHA256 hash of content."""
        return hashlib.sha256(content).hexdigest()


class LocalStorageBackend(StorageBackend):
    """
    Local filesystem storage backend for bundled installations.

    Files are stored under a base directory (default: /data/kb_files).
    In Docker, this is mounted as a volume.
    """

    def __init__(self, base_path: str = "/data/kb_files"):
        """
        Initialize local storage.

        Args:
            base_path: Base directory for file storage
        """
        self.base_path = Path(base_path)
        logger.info(f"LocalStorageBackend initialized with base_path: {self.base_path}")

    async def _ensure_directory(self, file_path: Path) -> None:
        """Ensure parent directory exists."""
        parent = file_path.parent
        if not parent.exists():
            await aiofiles.os.makedirs(str(parent), exist_ok=True)

    def _get_full_path(self, path: str) -> Path:
        """Get full filesystem path."""
        base = self.base_path.resolve()
        candidate = (base / path).resolve()
        if candidate == base or not candidate.is_relative_to(base):
            raise ValueError("Invalid storage path")
        return candidate

    async def upload(
        self,
        file_content: bytes,
        path: str,
        content_type: Optional[str] = None
    ) -> str:
        """Upload file to local filesystem."""
        full_path = self._get_full_path(path)
        await self._ensure_directory(full_path)

        async with aiofiles.open(full_path, "wb") as f:
            await f.write(file_content)

        logger.debug(f"Uploaded file to {full_path} ({len(file_content)} bytes)")
        return f"local://{path}"

    def _partial_path(self, path: str) -> Path:
        digest = hashlib.sha256(path.encode()).hexdigest()
        return self._get_full_path(path).with_name(f".incoming-{digest}")

    async def discard_partial(self, path: str) -> None:
        self._partial_path(path).unlink(missing_ok=True)

    async def upload_once(self, chunks, path: str, size: int) -> None:
        """Expose a complete object atomically and never overwrite an existing revision."""
        target = self._get_full_path(path)
        await self._ensure_directory(target)
        temporary = self._partial_path(path)
        written = 0
        try:
            async with aiofiles.open(temporary, "xb") as stream:
                async for chunk in chunks:
                    written += len(chunk)
                    if written > size:
                        raise ValueError("Upload exceeds the declared size")
                    await stream.write(chunk)
            if written != size:
                raise ValueError("Incomplete file upload")
            os.link(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)

    async def upload_stream(
        self, file_stream: BinaryIO, path: str, content_type: Optional[str] = None
    ) -> str:
        full_path = self._get_full_path(path)
        await self._ensure_directory(full_path)

        async with aiofiles.open(full_path, "wb") as f:
            # Read in chunks to handle large files
            chunk_size = 8192
            while True:
                chunk = file_stream.read(chunk_size)
                if not chunk:
                    break
                await f.write(chunk)

        logger.debug(f"Uploaded file stream to {full_path}")
        return f"local://{path}"

    async def chunks(self, path: str, limit: int = 1024 * 1024):
        target = self._get_full_path(path.removeprefix("local://"))
        async with aiofiles.open(target, "rb") as stream:
            while chunk := await stream.read(limit):
                yield chunk

    async def download(self, path: str) -> bytes:
        """Download file from local filesystem."""
        # Handle both local:// prefix and raw paths
        if path.startswith("local://"):
            path = path[8:]  # Remove "local://" prefix

        full_path = self._get_full_path(path)

        if not full_path.exists():
            raise FileNotFoundError(f"File not found: {path}")

        async with aiofiles.open(full_path, "rb") as f:
            content = await f.read()

        logger.debug(f"Downloaded file from {full_path} ({len(content)} bytes)")
        return content

    async def delete(self, path: str) -> bool:
        """Delete file from local filesystem."""
        if path.startswith("local://"):
            path = path[8:]

        full_path = self._get_full_path(path)

        if not full_path.exists():
            return False

        await aiofiles.os.remove(str(full_path))
        logger.debug(f"Deleted file: {full_path}")
        return True

    async def exists(self, path: str) -> bool:
        """Check if file exists in local filesystem."""
        if path.startswith("local://"):
            path = path[8:]

        full_path = self._get_full_path(path)
        return full_path.exists()

    async def get_url(self, path: str, expiry_hours: int = 1) -> str:
        """Expose only a logical handle. Downloads pass through the authenticated API."""
        self._get_full_path(path.removeprefix("local://"))
        return self.persisted_path(path)

    async def get_blob_properties(self, path: str) -> Optional[dict]:
        """Stat a local file (parity so register/finalize can run in local dev)."""
        import mimetypes

        if path.startswith("local://"):
            path = path[8:]

        full_path = self._get_full_path(path)
        if not full_path.exists():
            return None

        stat_result = await aiofiles.os.stat(str(full_path))
        content_type, _ = mimetypes.guess_type(str(full_path))
        return {"size": stat_result.st_size, "content_type": content_type, "content_md5": None}

    def persisted_path(self, key: str) -> str:
        if key.startswith("local://"):
            return key
        return f"local://{key}"


_storage_backend: Optional[StorageBackend] = None
_files_storage_backend: Optional[StorageBackend] = None


def _backend(bucket: str, variable: str, default: str) -> StorageBackend:
    if os.getenv("MODULEX_POSTGRES_FILES") == "1":
        from .postgres_storage import PostgresStorageBackend
        return PostgresStorageBackend(bucket)
    return LocalStorageBackend(base_path=os.getenv(variable, default))


def get_storage_backend() -> StorageBackend:
    """Document uploads and the ingestion worker share the knowledge bucket."""
    global _storage_backend
    if _storage_backend is None:
        _storage_backend = _backend("knowledge", "KB_FILES_PATH", "/data/knowledge")
    return _storage_backend


def reset_storage_backend() -> None:
    global _storage_backend
    _storage_backend = None


def get_files_storage_backend() -> StorageBackend:
    """Workspace files must stay separate from knowledge documents."""
    global _files_storage_backend
    if _files_storage_backend is None:
        _files_storage_backend = _backend("files", "ORG_FILES_PATH", "/data/files")
    return _files_storage_backend


def reset_files_storage_backend() -> None:
    global _files_storage_backend
    _files_storage_backend = None
