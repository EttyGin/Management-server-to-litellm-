"""FastAPI server that manages LiteLLM keys under a metadata/tag convention.

Run: uvicorn app.main:app --reload --port 8080
"""

from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, EmailStr, Field

from .convention import REQUIRED_FIELDS, build_tags, missing_fields, plan_migration
from .litellm_client import LiteLLMClient, LiteLLMError
from .settings import get_settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    app.state.client = LiteLLMClient(
        base_url=settings.base_url,
        admin_key=settings.admin_key,
        tags_enabled=settings.tags_enabled,
    )
    try:
        yield
    finally:
        await app.state.client.aclose()


app = FastAPI(title="LiteLLM Key Manager", lifespan=lifespan)


def get_client() -> LiteLLMClient:
    return app.state.client


@app.get("/health")
async def health() -> Dict[str, str]:
    return {"status": "ok"}


class KeyCreateRequest(BaseModel):
    description: str
    owner_email: EmailStr
    owner_name: str
    team: str
    usage_type: str = Field(description="e.g. personal / public / agent / internal")
    priority: str = Field(description="e.g. high / medium / low")
    project: str
    environment: str = Field(description="e.g. prod / staging / dev")
    key_alias: Optional[str] = None


class KeyUpdateRequest(BaseModel):
    description: Optional[str] = None
    owner_email: Optional[EmailStr] = None
    owner_name: Optional[str] = None
    team: Optional[str] = None
    usage_type: Optional[str] = None
    priority: Optional[str] = None
    project: Optional[str] = None
    environment: Optional[str] = None


def _metadata_of(key: Dict[str, Any]) -> Dict[str, Any]:
    return key.get("metadata") or {}


def _summary(key: Dict[str, Any]) -> Dict[str, Any]:
    md = _metadata_of(key)
    summary = {f: md.get(f) for f in REQUIRED_FIELDS}
    summary["token"] = key.get("token")
    summary["key_alias"] = key.get("key_alias")
    summary["tags"] = md.get("tags") or []
    return summary


@app.post("/keys", status_code=201)
async def create_key(
    body: KeyCreateRequest, client: LiteLLMClient = Depends(get_client)
) -> Dict[str, Any]:
    metadata = body.model_dump(exclude={"key_alias"})
    metadata["owner_email"] = str(metadata["owner_email"])
    tags = build_tags(metadata)
    try:
        result = await client.generate_key(
            metadata=metadata, tags=tags, key_alias=body.key_alias
        )
    except LiteLLMError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)
    return {
        "key": result.get("key"),
        "token": result.get("token_id") or result.get("token"),
        "key_alias": result.get("key_alias"),
        "metadata": metadata,
        "tags": tags,
    }


@app.get("/keys")
async def list_keys(
    usage_type: Optional[str] = Query(None),
    team: Optional[str] = Query(None),
    environment: Optional[str] = Query(None),
    owner_email: Optional[str] = Query(None),
    priority: Optional[str] = Query(None),
    project: Optional[str] = Query(None),
    client: LiteLLMClient = Depends(get_client),
) -> Dict[str, Any]:
    filters = {
        "usage_type": usage_type,
        "team": team,
        "environment": environment,
        "owner_email": owner_email,
        "priority": priority,
        "project": project,
    }
    active = {k: v for k, v in filters.items() if v is not None}

    try:
        all_keys = await client.list_all_keys()
    except LiteLLMError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)

    matched = [
        key
        for key in all_keys
        if all(_metadata_of(key).get(f) == v for f, v in active.items())
    ]
    return {"count": len(matched), "filters": active, "keys": [_summary(k) for k in matched]}


@app.patch("/keys/{key}")
async def update_key(
    key: str, body: KeyUpdateRequest, client: LiteLLMClient = Depends(get_client)
) -> Dict[str, Any]:
    updates = body.model_dump(exclude_none=True)
    if "owner_email" in updates:
        updates["owner_email"] = str(updates["owner_email"])
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    try:
        info = await client.get_key_info(key)
    except LiteLLMError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)

    metadata = dict(info.get("metadata") or {})
    metadata.update(updates)
    metadata.pop("tags", None)
    tags = build_tags(metadata)

    try:
        await client.update_key(key=key, metadata=metadata, tags=tags)
    except LiteLLMError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)

    metadata["tags"] = tags
    return {"key": key, "updated_fields": list(updates), "metadata": metadata}


@app.post("/keys/migrate")
async def migrate_keys(
    dry_run: bool = Query(True, description="Preview changes without writing"),
    client: LiteLLMClient = Depends(get_client),
) -> Dict[str, Any]:
    try:
        all_keys = await client.list_all_keys()
    except LiteLLMError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)

    report: List[Dict[str, Any]] = []
    for key in all_keys:
        token = key.get("token")
        new_metadata, changes = plan_migration(_metadata_of(key))
        if not changes:
            continue

        applied = False
        error = None
        if not dry_run and token:
            tags = new_metadata.pop("tags", [])
            try:
                await client.update_key(key=token, metadata=new_metadata, tags=tags)
                applied = True
            except LiteLLMError as e:
                error = e.detail

        report.append(
            {
                "token": token,
                "key_alias": key.get("key_alias"),
                "changes": changes,
                "applied": applied,
                "error": error,
            }
        )

    return {
        "dry_run": dry_run,
        "scanned": len(all_keys),
        "changed": len(report),
        "report": report,
    }


@app.get("/keys/validate")
async def validate_keys(
    client: LiteLLMClient = Depends(get_client),
) -> Dict[str, Any]:
    try:
        all_keys = await client.list_all_keys()
    except LiteLLMError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)

    non_compliant = []
    for key in all_keys:
        missing = missing_fields(_metadata_of(key))
        if missing:
            non_compliant.append(
                {
                    "token": key.get("token"),
                    "key_alias": key.get("key_alias"),
                    "missing": missing,
                }
            )

    return {
        "scanned": len(all_keys),
        "non_compliant_count": len(non_compliant),
        "non_compliant": non_compliant,
    }
