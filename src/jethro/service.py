"""One JSON boundary for programs that do not hold an ``Engine``.

    response = call(engine, "propose_for", {"task_id": ..., "participant_id": ..., "because": ...})

The operations are those in ``jethro contract``. The host opens the engine and
binds the caller, so a request cannot say who it comes from. ``batch`` sends
several operations that are saved together or not at all.
"""

from __future__ import annotations

import inspect
import json
from typing import Any

from jethro.contracts import CAPABILITIES, READS
from jethro.engine import Engine
from jethro.errors import JethroError
from jethro.store import plain_copy

SCHEMA = "jethro.response.v1"
OPERATIONS = frozenset(name for _, names, _ in CAPABILITIES for name in names)
# The request is sound and nothing was saved: read again and repeat it.
RETRYABLE = frozenset({"store.conflict"})


def call(
    engine: Engine, operation: str, arguments: dict[str, Any] | None = None, *, read_only: bool = False,
) -> dict[str, Any]:
    """Run one operation. Every refusal is an answer, not an exception."""
    try:
        if operation == "batch":
            result = _batch(engine, arguments or {}, read_only)
        else:
            result = _run(engine, operation, arguments or {}, read_only)
        return {"schema": SCHEMA, "ok": True, "revision": engine.store.borrow()["revision"], "result": result}
    except JethroError as exc:
        return _refused(exc.code, str(exc))
    except ValueError as exc:
        return _refused("request.value", str(exc))


def _run(engine: Engine, operation: str, arguments: dict[str, Any], read_only: bool) -> Any:
    if operation not in OPERATIONS:
        raise JethroError("request.operation", f"unknown operation {operation!r}; jethro contract lists them")
    if read_only and operation not in READS:
        raise JethroError("request.read_only", f"{operation} changes the workspace")
    method = getattr(engine, operation)
    if not isinstance(arguments, dict):
        raise JethroError("request.arguments", "arguments is an object of named values")
    try:
        json.dumps(arguments, allow_nan=False)
        inspect.signature(method).bind(**arguments)
    except (TypeError, ValueError) as exc:
        raise JethroError("request.arguments", f"{operation}: {exc}") from exc
    try:
        return plain_copy(method(**arguments))
    except (TypeError, AttributeError) as exc:
        raise JethroError("request.arguments", f"{operation}: a value has the wrong type ({exc})") from exc


def _batch(engine: Engine, arguments: dict[str, Any], read_only: bool) -> list[Any]:
    operations = arguments.get("operations")
    if set(arguments) != {"operations"} or not isinstance(operations, list) or not all(
        isinstance(item, dict) and set(item) <= {"operation", "arguments"} and item.get("operation")
        for item in operations
    ):
        raise JethroError("request.arguments", "batch takes operations: a list of {operation, arguments}")
    with engine.batch():
        return [_run(engine, item["operation"], item.get("arguments") or {}, read_only) for item in operations]


def _refused(code: str, message: str) -> dict[str, Any]:
    return {
        "schema": SCHEMA, "ok": False,
        "error": {"code": code, "message": message, "retryable": code in RETRYABLE},
    }
