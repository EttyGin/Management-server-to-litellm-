import os

os.environ.setdefault("LITELLM_MASTER_KEY", "sk-test")

import pytest
from fastapi.testclient import TestClient

from app.convention import build_tags
from app.main import app, get_client


class FakeClient:
    """In-memory stand-in for LiteLLMClient, mirroring the proxy's behavior of
    storing tags inside metadata["tags"]."""

    def __init__(self, keys=None):
        self.keys = keys or []

    async def list_all_keys(self):
        return self.keys

    def _store_tags(self, metadata, tags):
        md = dict(metadata)
        md["tags"] = tags
        return md

    async def generate_key(self, metadata, tags, key_alias=None):
        token = f"hash-{len(self.keys)}"
        self.keys.append(
            {
                "token": token,
                "key_alias": key_alias,
                "metadata": self._store_tags(metadata, tags),
            }
        )
        return {"key": f"sk-{token}", "token_id": token, "key_alias": key_alias}

    async def get_key_info(self, key):
        for k in self.keys:
            if k["token"] == key:
                return k
        raise AssertionError("key not found")

    async def update_key(self, key, metadata, tags):
        for k in self.keys:
            if k["token"] == key:
                k["metadata"] = self._store_tags(metadata, tags)
                return k
        raise AssertionError("key not found")


def make_key(token, **fields):
    return {"token": token, "key_alias": fields.pop("alias", None), "metadata": fields}


def client_with(keys):
    fake = FakeClient(keys)
    app.dependency_overrides[get_client] = lambda: fake
    tc = TestClient(app)
    return tc, fake


def teardown_function():
    app.dependency_overrides.clear()


COMPLIANT = dict(
    description="d",
    owner_email="a@b.com",
    owner_name="A",
    team="backend",
    usage_type="agent",
    priority="high",
    project="etl",
    environment="prod",
)


def test_create_sets_metadata_and_tags():
    tc, fake = client_with([])
    resp = tc.post("/keys", json={**COMPLIANT, "key_alias": "my-key"})
    assert resp.status_code == 201
    body = resp.json()
    assert body["tags"] == ["usage_type:agent", "team:backend", "env:prod"]
    assert fake.keys[0]["metadata"]["owner_email"] == "a@b.com"
    assert fake.keys[0]["metadata"]["tags"] == body["tags"]


def test_list_filters_by_usage_type():
    keys = [
        make_key("k1", **{**COMPLIANT, "usage_type": "agent", "tags": build_tags(COMPLIANT)}),
        make_key("k2", **{**COMPLIANT, "usage_type": "personal"}),
    ]
    tc, _ = client_with(keys)
    resp = tc.get("/keys", params={"usage_type": "agent"})
    body = resp.json()
    assert body["count"] == 1
    assert body["keys"][0]["token"] == "k1"


def test_list_filters_combine_as_and():
    keys = [
        make_key("k1", **{**COMPLIANT, "team": "backend", "environment": "prod"}),
        make_key("k2", **{**COMPLIANT, "team": "backend", "environment": "dev"}),
    ]
    tc, _ = client_with(keys)
    resp = tc.get("/keys", params={"team": "backend", "environment": "prod"})
    assert [k["token"] for k in resp.json()["keys"]] == ["k1"]


def test_validate_reports_missing_fields():
    keys = [
        make_key("good", **COMPLIANT),
        make_key("bad", description="d", team="backend"),
    ]
    tc, _ = client_with(keys)
    body = tc.get("/keys/validate").json()
    assert body["non_compliant_count"] == 1
    entry = body["non_compliant"][0]
    assert entry["token"] == "bad"
    assert "owner_email" in entry["missing"]


def test_migrate_dry_run_reports_without_writing():
    keys = [make_key("k1", **{**COMPLIANT, "owner_email": "", "tags": ["a@b.com"]})]
    tc, fake = client_with(keys)
    body = tc.post("/keys/migrate", params={"dry_run": True}).json()
    assert body["changed"] == 1
    assert body["report"][0]["applied"] is False
    assert fake.keys[0]["metadata"]["owner_email"] == ""


def test_migrate_apply_writes_normalized_metadata():
    keys = [make_key("k1", **{**COMPLIANT, "owner_email": "", "tags": ["a@b.com"]})]
    tc, fake = client_with(keys)
    body = tc.post("/keys/migrate", params={"dry_run": False}).json()
    assert body["report"][0]["applied"] is True
    assert fake.keys[0]["metadata"]["owner_email"] == "a@b.com"
    assert "a@b.com" not in fake.keys[0]["metadata"]["tags"]


def test_patch_merges_and_recomputes_tags():
    keys = [make_key("k1", **{**COMPLIANT, "tags": build_tags(COMPLIANT)})]
    tc, fake = client_with(keys)
    resp = tc.patch("/keys/k1", json={"environment": "staging"})
    assert resp.status_code == 200
    md = fake.keys[0]["metadata"]
    assert md["environment"] == "staging"
    assert "env:staging" in md["tags"]
    assert "env:prod" not in md["tags"]
    assert md["description"] == "d"
