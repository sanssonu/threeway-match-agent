"""Lightweight tracing: structured JSON log lines per pipeline step.

Lambda sends stdout to CloudWatch Logs, where each line can be queried (Logs Insights) and joined
by ``case_id``. X-Ray tracing is switched on separately in the CDK stack. An exporter (for
example Langfuse) can be attached with ``add_exporter``; none is wired by default because that
needs an account and keys, and an untested integration would be a claim without evidence.
"""

from __future__ import annotations

import json
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

_exporters: list[Callable[[dict], None]] = []


def add_exporter(fn: Callable[[dict], None]) -> None:
    _exporters.append(fn)


def clear_exporters() -> None:
    _exporters.clear()


@contextmanager
def span(name: str, case_id: str = "", **meta: object) -> Iterator[dict]:
    """Time a step. Yields a dict the caller can add fields to; emitted on exit (even on error)."""
    record: dict = {"span": name, "case_id": case_id, **meta}
    t0 = time.perf_counter()
    try:
        yield record
    except Exception as e:
        record["error"] = repr(e)
        raise
    finally:
        record["seconds"] = round(time.perf_counter() - t0, 3)
        print(json.dumps(record, default=str), file=sys.stdout, flush=True)
        for export in _exporters:
            try:
                export(record)
            except Exception:  # tracing must never break a decision
                pass
