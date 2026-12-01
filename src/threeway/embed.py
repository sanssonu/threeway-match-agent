"""Embedding-based description similarity for line alignment (plugs into ``match.align_lines``).

Lexical similarity cannot tell that "Zinc screw with six-sided head, 8mm dia" is the same item as
"Hex bolt M8 x 40mm zinc plated". An embedding model can. The matcher stays deterministic:
embeddings only supply one of the three scores (description, quantity, price) that it combines,
and an ambiguous alignment still routes the invoice to human review (see pipeline.py).

Vectors are memoised in memory and optionally in a JSON file, so each distinct description is
embedded once; catalogue-like text makes the cost negligible.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from threeway.match import lexical_similarity

DEFAULT_MODEL = "amazon.titan-embed-text-v2:0"


class TitanEmbedder:
    def __init__(
        self,
        client=None,
        region: str | None = None,
        model_id: str = DEFAULT_MODEL,
        dimensions: int = 256,
        cache_path: Path | None = None,
    ):
        if client is None:
            import boto3

            client = boto3.client("bedrock-runtime", region_name=region)
        self.client, self.model_id, self.dimensions = client, model_id, dimensions
        self.cache_path = cache_path
        self._memo: dict[str, list[float]] = {}
        if cache_path and cache_path.exists():
            self._memo = json.loads(cache_path.read_text())
        self.calls = 0

    def embed(self, text: str) -> np.ndarray:
        key = text.strip().lower()
        if key not in self._memo:
            body = json.dumps({"inputText": key, "dimensions": self.dimensions, "normalize": True})
            resp = self.client.invoke_model(modelId=self.model_id, body=body)
            self._memo[key] = json.loads(resp["body"].read())["embedding"]
            self.calls += 1
        return np.asarray(self._memo[key], dtype=float)

    def save(self) -> None:
        if self.cache_path:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps(self._memo))


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    return float(a @ b / (na * nb)) if na and nb else 0.0


class EmbeddingSimilarity:
    """Callable ``(a, b) -> 0..1``. ``mode``: "embedding" (cosine only), "blend" (mean of lexical
    and embedding) or "max" (the more generous of the two)."""

    def __init__(self, embedder, mode: str = "blend", floor: float = 0.0):
        if mode not in ("embedding", "blend", "max"):
            raise ValueError(mode)
        self.embedder, self.mode, self.floor = embedder, mode, floor

    def __call__(self, a: str, b: str) -> float:
        # rescale so unrelated catalogue text (cosine ~ floor) maps to ~0
        raw = cosine(self.embedder.embed(a), self.embedder.embed(b))
        emb = max(0.0, (raw - self.floor) / (1 - self.floor)) if self.floor else max(0.0, raw)
        if self.mode == "embedding":
            return emb
        lex = lexical_similarity(a, b)
        return (emb + lex) / 2 if self.mode == "blend" else max(emb, lex)
