"""Saved research definitions and explicit offline binding; no search or ingestion.

Schema/policy files are read from this repository, as in the existing backend.
Raw query text and metadata spelling are preserved, never silently normalized.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from .common import ROOT, canonical, identity, parse_time
from .query import validate_query


class EventValidationError(ValueError):
    """Invalid or ambiguous saved research definition."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise EventValidationError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _invalid_constant(value):
    raise EventValidationError(f"Non-finite JSON value: {value}")


def read_json(path):
    """Strict JSON only: reject duplicate keys and nonstandard NaN/Infinity."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"),
                          object_pairs_hook=_unique_object,
                          parse_constant=_invalid_constant)
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise EventValidationError(str(exc)) from exc


def _structure(value, schema_file):
    schema = read_json(ROOT / "schemas" / schema_file)
    errors = sorted(Draft202012Validator(schema, format_checker=FormatChecker())
                    .iter_errors(value), key=lambda e: str(list(e.absolute_path)))
    if errors:
        error = errors[0]
        path = ".".join(map(str, error.absolute_path)) or "$"
        raise EventValidationError(f"{path}: {error.message}")


def validate_event(event):
    """Offline structure, bounds, uniqueness, and existing dialect validation.

    Analyzer-resolved measurement validity and vocabulary expansion limits still
    require the pinned engine at execution. No independent Boolean parser here.
    """
    _structure(event, "saved_event.schema.json")
    try:
        start, end = parse_time(event["search_start"]), parse_time(event["search_end"])
    except ValueError as exc:
        raise EventValidationError(f"search interval: {exc}") from exc
    if start >= end:
        raise EventValidationError("search_start must be earlier than search_end")
    ids = [m["id"] for m in event["measurements"]]
    if len(ids) != len(set(ids)):
        raise EventValidationError("Measurement IDs must be unique")
    if any(not m["text"].strip() for m in event["measurements"]):
        raise EventValidationError("Measurement text must not be blank")
    filters = event.get("filters", {})
    if filters.get("show_name_missing") and filters.get("show_names"):
        raise EventValidationError("Conflicting show filters")
    try:
        validate_query(event["query"], read_json(ROOT / "config/query_policy.json"))
    except ValueError as exc:
        raise EventValidationError(f"query: {exc}") from exc
    return deepcopy(event)


def load_event(path):
    return validate_event(read_json(path))


def event_sha256(event):
    """Hash canonical JSON, including notes/version; ordering of keys is immaterial.

    Arrays, exact raw query spelling, absent optional fields and timestamps remain
    significant. This is definition identity, not Boolean equivalence or a run ID.
    """
    return identity(validate_event(event))


def bind_event(event, settings):
    """Bind a portable event to explicit execution settings without mutating either.

    Return both the existing backend-compatible definition and a provenance receipt.
    No aliases are resolved, no engine contacted, and no execution is implied.
    """
    event = validate_event(event)
    required = {"corpus", "semantics_version", "context_policy_id", "timeline", "context_expansion"}
    if not isinstance(settings, dict) or set(settings) != required:
        raise EventValidationError("Execution settings must contain exactly: " + ", ".join(sorted(required)))
    definition = {
        "schema_version": 1, "event_id": event["event_id"],
        "revision": event["query_version"], "title": event["event_name"],
        "description": event.get("notes", "").strip() or event["event_name"],
        "references": [], "query": event["query"],
        "time": {"start_inclusive": event["search_start"], "end_exclusive": event["search_end"]},
        "filters": deepcopy(event.get("filters", {})),
        "measurements": deepcopy(event["measurements"]),
        "occurrence_scopes": deepcopy(event["occurrence_scopes"]),
        **deepcopy(settings),
    }
    _structure(definition, "event_query.schema.json")
    return {"binding_schema_version": 1, "saved_event": event,
            "saved_event_sha256": event_sha256(event),
            "execution_definition": definition,
            "execution_definition_sha256": identity(definition)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("event", type=Path)
    parser.add_argument("--settings", type=Path, help="Explicit corpus/policy/timeline/expansion JSON")
    parser.add_argument("--output", type=Path, help="New binding/validation JSON file; never overwritten")
    args = parser.parse_args(argv)
    try:
        event = load_event(args.event)
        result = bind_event(event, read_json(args.settings)) if args.settings else {
            "saved_event": event, "saved_event_sha256": event_sha256(event)}
        rendered = canonical(result) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf-8") as stream:
                stream.write(rendered)
        else:
            print(rendered, end="")
    except (OSError, ValueError) as exc:
        parser.exit(2, f"saved event: {exc}\n")


if __name__ == "__main__":
    main()
