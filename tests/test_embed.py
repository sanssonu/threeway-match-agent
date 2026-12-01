"""Embedding similarity: plumbing and the alignment it enables (fake embedder, no AWS)."""

from __future__ import annotations

import io
import json

import numpy as np
import pytest

from threeway.embed import EmbeddingSimilarity, TitanEmbedder, cosine
from threeway.match import align_lines


class FakeBedrock:
    def __init__(self, vectors: dict[str, list[float]]):
        self.vectors, self.calls = vectors, 0

    def invoke_model(self, modelId, body):  # noqa: N803
        self.calls += 1
        text = json.loads(body)["inputText"]
        return {"body": io.BytesIO(json.dumps({"embedding": self.vectors[text]}).encode())}


def test_cosine_basics():
    assert cosine(np.array([1.0, 0]), np.array([1.0, 0])) == pytest.approx(1.0)
    assert cosine(np.array([1.0, 0]), np.array([0, 1.0])) == pytest.approx(0.0)
    assert cosine(np.zeros(2), np.array([1.0, 0])) == 0.0


def test_each_distinct_text_is_embedded_once_and_disk_cache_roundtrips(tmp_path):
    client = FakeBedrock({"a": [1.0, 0.0], "b": [0.0, 1.0]})
    emb = TitanEmbedder(client, cache_path=tmp_path / "e.json")
    for t in ("A", "a ", "b", "B", "a"):
        emb.embed(t)
    assert client.calls == 2
    emb.save()
    again = TitanEmbedder(FakeBedrock({}), cache_path=tmp_path / "e.json")
    assert again.embed("a").tolist() == [1.0, 0.0]  # served from disk, no client call needed


def test_modes_and_validation():
    emb = TitanEmbedder(FakeBedrock({"x": [1.0, 0.0], "y": [1.0, 0.0], "z": [0.0, 1.0]}))
    assert EmbeddingSimilarity(emb, "embedding")("x", "y") == pytest.approx(1.0)
    assert EmbeddingSimilarity(emb, "embedding")("x", "z") == pytest.approx(0.0)
    assert EmbeddingSimilarity(emb, "max")("x", "z") >= 0.0
    with pytest.raises(ValueError):
        EmbeddingSimilarity(emb, "nonsense")


def test_embedding_pairs_reworded_lines_that_lexical_cannot():
    """Equal quantities, price-less GRN, reworded descriptions: meaning must decide."""
    from threeway.synth.generate import generate_triplet

    gt = generate_triplet(11, 5)
    po, grn = gt.po, gt.grn
    n = len(po.lines)
    assert n >= 2
    # fake semantic space: PO line k and GRN line k share a one-hot direction, descriptions differ
    vec, po_l, grn_l = {}, [], []
    for k, (p, g) in enumerate(zip(po.lines, grn.lines, strict=False)):
        v = [1.0 if j == k else 0.0 for j in range(n)]
        vec[f"po text {k}"], vec[f"grn text {k}"] = v, v
        qty = po.lines[0].quantity
        po_l.append(
            p.model_copy(update={"sku": None, "description": f"po text {k}", "quantity": qty})
        )
        grn_l.append(
            g.model_copy(update={"sku": None, "description": f"grn text {k}", "quantity": qty})
        )
    po2 = po.model_copy(update={"lines": po_l})
    grn2 = grn.model_copy(update={"lines": list(reversed(grn_l))})  # shuffled order
    inv2 = gt.invoice.model_copy(update={"lines": []})
    sim = EmbeddingSimilarity(TitanEmbedder(FakeBedrock(vec)), "embedding")
    pairs = {(a.po_line, a.grn_line) for a in align_lines(po2, grn2, inv2, sim=sim) if a.po_line}
    expected = {(po_l[k].line_no, grn_l[k].line_no) for k in range(n)}
    assert pairs == expected
