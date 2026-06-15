from app.convention import build_tags, missing_fields, plan_migration

FULL = {
    "description": "Nightly summarizer",
    "owner_email": "jane@acme.com",
    "owner_name": "Jane Doe",
    "team": "backend",
    "usage_type": "agent",
    "priority": "high",
    "project": "etl",
    "environment": "prod",
}


def test_build_tags_mirrors_three_dimensions():
    assert build_tags(FULL) == ["usage_type:agent", "team:backend", "env:prod"]


def test_build_tags_skips_missing_dimensions():
    assert build_tags({"team": "backend"}) == ["team:backend"]


def test_missing_fields_flags_absent_and_empty():
    md = dict(FULL)
    md.pop("project")
    md["owner_name"] = ""
    assert set(missing_fields(md)) == {"project", "owner_name"}


def test_compliant_key_has_no_missing_fields():
    assert missing_fields(FULL) == []


def test_migration_moves_email_tag_to_owner_email():
    md = {**FULL, "owner_email": "", "tags": ["jane@acme.com"]}
    new_md, changes = plan_migration(md)
    assert new_md["owner_email"] == "jane@acme.com"
    assert "jane@acme.com" not in new_md["tags"]
    assert any("owner_email" in c for c in changes)


def test_migration_moves_keyed_email_tag():
    md = {**FULL, "owner_email": "", "tags": ["owner_email:jane@acme.com"]}
    new_md, _ = plan_migration(md)
    assert new_md["owner_email"] == "jane@acme.com"
    assert "owner_email:jane@acme.com" not in new_md["tags"]


def test_migration_moves_email_from_wrong_metadata_field():
    md = {k: v for k, v in FULL.items() if k != "owner_email"}
    md["email"] = "jane@acme.com"
    new_md, changes = plan_migration(md)
    assert new_md["owner_email"] == "jane@acme.com"
    assert "email" not in new_md
    assert any("email" in c for c in changes)


def test_migration_normalizes_environment_tag_prefix():
    md = {k: v for k, v in FULL.items() if k != "environment"}
    md["tags"] = ["environment:staging"]
    new_md, _ = plan_migration(md)
    assert new_md["environment"] == "staging"
    assert "env:staging" in new_md["tags"]
    assert "environment:staging" not in new_md["tags"]


def test_migration_backfills_dimension_from_tag():
    md = {k: v for k, v in FULL.items() if k != "usage_type"}
    md["tags"] = ["usage_type:public"]
    new_md, _ = plan_migration(md)
    assert new_md["usage_type"] == "public"


def test_migration_does_not_overwrite_existing_owner_email():
    md = {**FULL, "tags": ["intruder@evil.com"]}
    new_md, changes = plan_migration(md)
    assert new_md["owner_email"] == "jane@acme.com"
    assert any("conflicting" in c for c in changes)


def test_migration_is_idempotent_on_compliant_key():
    md = {**FULL, "tags": build_tags(FULL)}
    new_md, changes = plan_migration(md)
    assert changes == []
    second_md, second_changes = plan_migration(new_md)
    assert second_changes == []
    assert second_md == new_md


def test_migration_preserves_unknown_tags():
    md = {**FULL, "tags": ["custom-routing-tag", *build_tags(FULL)]}
    new_md, _ = plan_migration(md)
    assert "custom-routing-tag" in new_md["tags"]
