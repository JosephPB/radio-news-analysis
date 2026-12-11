"""Validate the shared four-field event YAML format without backend or plotting imports."""
from datetime import date
import re

import yaml

FIELDS = ("title", "start_date", "end_date", "query")


def definition(raw):
    node = yaml.compose(raw, Loader=yaml.SafeLoader)
    if not isinstance(node, yaml.MappingNode):
        raise ValueError("Expected a mapping of four fields")
    values = {}
    for key, value in node.value:
        if (key.value not in FIELDS or key.value in values or
                value.tag != "tag:yaml.org,2002:str" or not value.value.strip()):
            raise ValueError("Use four distinct string fields and quote the dates")
        values[key.value] = value.value
    if set(values) != set(FIELDS):
        raise ValueError(f"Required fields are {', '.join(FIELDS)}")
    title = values["title"]
    if title in (".", "..") or re.search(r"[/\\\x00-\x1f]", title):
        raise ValueError("Title must be a single folder name")
    for field in ("start_date", "end_date"):
        value = values[field]
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError(f"{field} must use YYYY-MM-DD")
    if values["start_date"] >= values["end_date"]:
        raise ValueError("start_date must precede end_date")
    return values
