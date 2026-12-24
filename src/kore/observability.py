"""Emit only bounded operational metadata to stderr, never CLI protocol stdout."""
import json
import sys
import time
from contextlib import contextmanager

from .policy import Capability
from .providers import ProviderError


@contextmanager
def execution_event(request_id: str, kind: Capability):
    started = time.monotonic()
    status = "failed"
    error = None
    try:
        yield
        status = "accepted" if kind == "launch" else "completed"
    except ProviderError as exc:
        error = exc.code
        raise
    finally:
        record = {
            "event": "execution.finished", "request_id": request_id, "kind": kind,
            "status": status, "error_code": error,
            "duration_ms": round((time.monotonic() - started) * 1000),
        }
        try:
            print(json.dumps(record, separators=(",", ":")), file=sys.stderr, flush=True)
        except OSError:
            pass  # A broken journal must not turn a completed action into a retry.
