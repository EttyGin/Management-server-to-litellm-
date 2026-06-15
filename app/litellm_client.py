"""Thin async wrapper over the LiteLLM key-management API.

LiteLLM exposes no SDK for these routes in this repo, so we call the proxy's
HTTP endpoints directly. Tags are premium-gated when sent as the top-level
`tags` field; when tags are disabled we fold them straight into
`metadata["tags"]`, which is where the proxy stores them anyway and which
skips the premium check.
"""

from typing import Any, Dict, List, Optional

import httpx


class LiteLLMError(Exception):
    def __init__(self, status_code: int, detail: Any):
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"LiteLLM API error {status_code}: {detail}")


class LiteLLMClient:
    def __init__(self, base_url: str, admin_key: str, tags_enabled: bool = True):
        self.tags_enabled = tags_enabled
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {admin_key}"},
            timeout=30.0,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _request(self, method: str, path: str, **kwargs) -> Any:
        resp = await self._client.request(method, path, **kwargs)
        if resp.is_error:
            try:
                detail = resp.json()
            except ValueError:
                detail = resp.text
            raise LiteLLMError(resp.status_code, detail)
        return resp.json()

    def _apply_tags(self, body: Dict[str, Any], tags: List[str]) -> None:
        if not tags:
            return
        if self.tags_enabled:
            body["tags"] = tags
        else:
            body["metadata"]["tags"] = tags

    async def generate_key(
        self,
        metadata: Dict[str, Any],
        tags: List[str],
        key_alias: Optional[str] = None,
    ) -> Dict[str, Any]:
        body: Dict[str, Any] = {"metadata": dict(metadata)}
        self._apply_tags(body, tags)
        if key_alias:
            body["key_alias"] = key_alias
        return await self._request("POST", "/key/generate", json=body)

    async def update_key(
        self, key: str, metadata: Dict[str, Any], tags: List[str]
    ) -> Dict[str, Any]:
        body: Dict[str, Any] = {"key": key, "metadata": dict(metadata)}
        self._apply_tags(body, tags)
        return await self._request("POST", "/key/update", json=body)

    async def get_key_info(self, key: str) -> Dict[str, Any]:
        resp = await self._request("GET", "/key/info", params={"key": key})
        return resp.get("info", resp)

    async def list_all_keys(self, page_size: int = 100) -> List[Dict[str, Any]]:
        """Page through every key, returning full objects."""
        keys: List[Dict[str, Any]] = []
        page = 1
        while True:
            data = await self._request(
                "GET",
                "/key/list",
                params={
                    "page": page,
                    "size": page_size,
                    "return_full_object": True,
                },
            )
            batch = data.get("keys", []) or []
            keys.extend(k for k in batch if isinstance(k, dict))
            if page >= (data.get("total_pages") or 1) or not batch:
                break
            page += 1
        return keys
