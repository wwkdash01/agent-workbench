"""AG-UI 1.0 state projection for decoded wire events."""

import logging
from copy import deepcopy
from typing import Any

import jsonpatch
from jsonpointer import JsonPointer, JsonPointerException

_logger = logging.getLogger(__name__)


def apply_state(state: Any, event: dict[str, Any]) -> Any:
    """Replace on snapshot and apply each delta atomically, preserving replay inputs."""
    if event.get("type") == "STATE_SNAPSHOT":
        return deepcopy(event["snapshot"])
    if event.get("type") != "STATE_DELTA":
        return state

    delta = event.get("delta")
    operations = []
    if not isinstance(delta, list):
        raise ValueError("Expected a JSON Patch array")
    for index, operation in enumerate(delta):
        if not isinstance(operation, dict) or not isinstance(operation.get("op"), str):
            raise ValueError(f"Invalid /delta/{index}/op")
        op = operation["op"]
        if op not in jsonpatch.JsonPatch.operations:
            _logger.warning("Unknown operation at /delta/%d", index)
            continue
        if op in ("add", "replace", "test") and "value" not in operation:
            raise ValueError(f"Missing /delta/{index}/value")
        for key in ("path", "from") if op in ("copy", "move") else ("path",):
            pointer = operation.get(key)
            if not isinstance(pointer, str):
                raise ValueError(f"Invalid /delta/{index}/{key}")
            try:
                JsonPointer(pointer)
            except JsonPointerException as exc:
                raise ValueError(f"Invalid /delta/{index}/{key}") from exc
        operations.append(operation)

    try:
        # jsonpatch copies the document but can insert operation values by reference.
        return jsonpatch.apply_patch(state, deepcopy(operations))
    except (jsonpatch.JsonPatchException, JsonPointerException, LookupError,
            ValueError, TypeError, AttributeError, OverflowError) as exc:
        _logger.warning("Failed to apply state patch: %s", exc)
        return state
