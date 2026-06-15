"""Pure logic for the key-metadata convention.

Single source of truth is the LiteLLM `metadata` blob, which holds all eight
fields. The three low-cardinality dimensions (usage_type, team, environment)
are additionally mirrored into `metadata["tags"]` so they flow into enterprise
spend tracking and tag routing. These functions never touch the network so they
can be unit tested in isolation.
"""

from copy import deepcopy
from typing import Any, Dict, List, Tuple

REQUIRED_FIELDS: Tuple[str, ...] = (
    "description",
    "owner_email",
    "owner_name",
    "team",
    "usage_type",
    "priority",
    "project",
    "environment",
)

# metadata field -> tag prefix
TAG_MIRROR: Tuple[Tuple[str, str], ...] = (
    ("usage_type", "usage_type"),
    ("team", "team"),
    ("environment", "env"),
)

# tag prefix -> canonical metadata field (normalizes `environment:` to the `env:` mirror)
_DIM_TAG_PREFIXES: Dict[str, str] = {
    "usage_type": "usage_type",
    "team": "team",
    "env": "environment",
    "environment": "environment",
}

# metadata keys and tag prefixes that hold an email but under the wrong name
_EMAIL_ALIASES: Tuple[str, ...] = (
    "email",
    "owner",
    "contact",
    "contact_email",
    "user_email",
    "owner_mail",
)


def build_tags(metadata: Dict[str, Any]) -> List[str]:
    """Canonical tag mirror for the dimensions present in metadata."""
    tags: List[str] = []
    for field, prefix in TAG_MIRROR:
        value = metadata.get(field)
        if value:
            tags.append(f"{prefix}:{value}")
    return tags


def missing_fields(metadata: Dict[str, Any]) -> List[str]:
    """Required fields that are absent or empty. Empty list means compliant."""
    return [f for f in REQUIRED_FIELDS if not metadata.get(f)]


def _looks_like_email(value: Any) -> bool:
    return isinstance(value, str) and "@" in value


def plan_migration(
    metadata: Dict[str, Any],
) -> Tuple[Dict[str, Any], List[str]]:
    """Normalize one key's metadata to the convention.

    Returns the rewritten metadata (with `tags` rebuilt) and a list of
    human-readable changes. Idempotent: a compliant key yields no changes.
    """
    md = deepcopy(metadata)
    changes: List[str] = []

    raw_tags = md.get("tags") or []
    leftover_tags: List[str] = []

    for tag in raw_tags:
        if not isinstance(tag, str):
            leftover_tags.append(tag)
            continue

        if ":" in tag:
            prefix, value = tag.split(":", 1)
            prefix = prefix.strip().lower()
            value = value.strip()

            if prefix in _EMAIL_ALIASES or prefix == "owner_email":
                if _looks_like_email(value):
                    _set_owner_email(md, value, f"tag '{tag}'", changes)
                    continue

            if prefix in _DIM_TAG_PREFIXES:
                field = _DIM_TAG_PREFIXES[prefix]
                if value and not md.get(field):
                    md[field] = value
                    changes.append(f"backfilled {field}='{value}' from tag '{tag}'")
                continue

            leftover_tags.append(tag)
        elif _looks_like_email(tag):
            _set_owner_email(md, tag, "bare tag", changes)
        else:
            leftover_tags.append(tag)

    if not md.get("owner_email"):
        for alias in _EMAIL_ALIASES:
            if _looks_like_email(md.get(alias)):
                _set_owner_email(md, md[alias], f"metadata field '{alias}'", changes)
                break

    for alias in _EMAIL_ALIASES:
        if alias in md and md.get(alias) == md.get("owner_email"):
            md.pop(alias)
            changes.append(f"removed duplicate email field '{alias}'")

    canonical_tags = _rebuild_tags(md, leftover_tags)
    if canonical_tags != raw_tags:
        changes.append(f"tags {raw_tags} -> {canonical_tags}")
    md["tags"] = canonical_tags

    return md, changes


def _set_owner_email(
    md: Dict[str, Any], value: str, source: str, changes: List[str]
) -> None:
    if not md.get("owner_email"):
        md["owner_email"] = value
        changes.append(f"set owner_email='{value}' from {source}")
    elif md["owner_email"] != value:
        changes.append(
            f"ignored conflicting email '{value}' from {source} "
            f"(owner_email already '{md['owner_email']}')"
        )


def _rebuild_tags(md: Dict[str, Any], leftover_tags: List[str]) -> List[str]:
    canonical: List[str] = list(dict.fromkeys(leftover_tags))
    for mirror in build_tags(md):
        if mirror not in canonical:
            canonical.append(mirror)
    return canonical
