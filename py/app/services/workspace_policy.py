"""Self-hosted resource limits. There is no license server or subscription tier."""
import os


def workspace_policy() -> dict:
    def optional_limit(name):
        value = os.getenv(name)
        return max(0, int(value)) if value else None

    return {
        "feature": {"teammates": True, "mcp": True},
        "quota": {"projects": optional_limit("MAX_PROJECTS")},
        "max_knowledge_bases": optional_limit("MAX_KNOWLEDGE_BASES"),
        "storage": {
            "storage_bytes": optional_limit("MAX_STORAGE_BYTES"),
            "max_file_size_bytes": int(os.getenv("MAX_FILE_SIZE_BYTES", "52428800")),
        },
        "rate_limit": {
            "api": int(os.getenv("API_REQUESTS_PER_MINUTE", "1000")),
            "sync_exec": int(os.getenv("RUNS_PER_MINUTE", "120")),
        },
    }
