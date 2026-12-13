"""Offline multilingual document and query embeddings shared by the API and worker."""
from __future__ import annotations

import asyncio
from functools import lru_cache
import os
from pathlib import Path
import threading

from app.models.knowledge_base import EMBEDDING_COLUMN_DIMENSION

LOCAL_CONFIG = {
    "integration_name": "local", "provider_id": "local",
    "model_id": "paraphrase-multilingual-MiniLM-L12-v2", "dimension": EMBEDDING_COLUMN_DIMENSION,
}

# Serialize CPU work per process so simultaneous uploads cannot multiply peak model memory.
_model_lock = threading.Lock()


@lru_cache(maxsize=1)
def _model():
    # Initialization itself can create a persistent identifier. Cover direct library use
    # as well as the worker and API processes started with our private environment.
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    import onnxruntime as runtime
    from tokenizers import Tokenizer

    folder = Path(os.environ.get("MODULEX_MODEL_DIR", "/opt/modulex/model"))
    tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=128)
    tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
    options = runtime.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    options.log_severity_level = 3
    session = runtime.InferenceSession(
        str(folder / "model.onnx"), sess_options=options, providers=["CPUExecutionProvider"],
    )
    return tokenizer, session


def _encode(texts: list[str]) -> list[list[float]]:
    import numpy as np

    vectors = []
    with _model_lock:
        tokenizer, session = _model()
        for text in texts:
            # Tokenizer overflow windows preserve the end of long document chunks.
            first = tokenizer.encode(text)
            windows = [first, *first.overflowing]
            total = np.zeros(384, dtype=np.float64)
            for start in range(0, len(windows), 8):
                batch = windows[start:start + 8]
                width = max(len(window.ids) for window in batch)
                ids = np.full((len(batch), width), 1, dtype=np.int64)
                mask = np.zeros_like(ids)
                for row, window in enumerate(batch):
                    ids[row, :len(window.ids)] = window.ids
                    mask[row, :len(window.ids)] = window.attention_mask
                hidden = session.run(None, {
                    "input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids),
                })[0]
                total += (hidden * mask[..., None]).sum(axis=(0, 1))
            norm = np.linalg.norm(total)
            if not np.isfinite(norm) or norm == 0:
                raise ValueError("Invalid embedding")
            # Zero extension preserves cosine distance and the original pgvector schema.
            vectors.append(np.pad(total / norm, (0, EMBEDDING_COLUMN_DIMENSION - 384)).tolist())
    return vectors


async def embed(texts: list[str]) -> list[list[float]]:
    return await asyncio.to_thread(_encode, texts)
