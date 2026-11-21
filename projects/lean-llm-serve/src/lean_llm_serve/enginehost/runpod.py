"""RunPodHost: thin RunPod REST adapter (httpx). Never constructed or called by the test suite
except over `httpx.MockTransport`.

Credential scope (D1, S19): the key is a RunPod *restricted* key that the operator creates with
Pod read/write only (no billing, templates, volumes, endpoints or team access). This class only
ever calls `POST /pods`, `GET /pods`, `GET /pods/{id}` and `DELETE /pods/{id}` on the one fixed API
host. The engine URL is built from the validated pod id and a fixed proxy pattern, never from a
response field (S15).

Field names: RunPod API v2 (verified against docs.runpod.io on 2026-11-21, see docs/build-plan.md
section 6). REST v1 (`rest.runpod.io/v1`) is documented as retired on 2026-11-15, so v1 names
(imageName, gpuTypeIds, desiredStatus, costPerHr) are NOT used. All provider field names are isolated
in `_create_body`, `_instance` and `list_named`.
"""

from __future__ import annotations

import logging
import math
import re
from typing import Any

import httpx

from .base import HostError, HostInstance

log = logging.getLogger("lean_llm_serve.runpod")

API_BASE = "https://api.runpod.io/v2"  # fixed: not configurable, so a bad env var cannot redirect the key
ENGINE_PORT = 8080
MAX_LIST_PAGES = 10
POD_ID_RE = re.compile(r"[a-z0-9]{1,64}")
# Short names accepted in ENGINE_GPU_TYPES -> RunPod gpuTypeIds. Unknown names pass through unchanged.
GPU_IDS = {
    "A5000": "NVIDIA RTX A5000",
    "3090": "NVIDIA GeForce RTX 3090",
    "A40": "NVIDIA A40",
    "L4": "NVIDIA L4",
}


def proxy_url(pod_id: str) -> str:
    if not POD_ID_RE.fullmatch(pod_id):
        raise HostError("error", "invalid pod id")
    return f"https://{pod_id}-{ENGINE_PORT}.proxy.runpod.net"


class RunPodHost:
    def __init__(
        self,
        api_key: str,
        *,
        image: str,
        network_volume_id: str,
        gpu_types: tuple[str, ...],
        extra_env: dict[str, str] | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not (api_key and image and network_volume_id and gpu_types):
            raise ValueError("RunPodHost needs api_key, image, network_volume_id and gpu_types")
        self._image = image
        self._volume = network_volume_id
        self._gpus = [GPU_IDS.get(g, g) for g in gpu_types]
        self._env = dict(extra_env or {})
        self._client = client or httpx.AsyncClient(follow_redirects=False, trust_env=False)  # no env proxy or netrc for the key
        self._headers = {"Authorization": f"Bearer {api_key}"}

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _call(
        self, method: str, path: str, *, json: Any = None, params: dict[str, Any] | None = None, ok_missing: bool = False
    ) -> Any:
        try:
            resp = await self._client.request(
                method, API_BASE + path, json=json, params=params, headers=self._headers, timeout=30.0
            )
        except httpx.HTTPError as exc:  # timeouts and transport errors: ambiguous, the controller reconciles
            raise HostError("error", type(exc).__name__) from None
        if resp.status_code == 404 and ok_missing:
            return None
        if resp.status_code in (401, 403):
            raise HostError("unauthorized")
        if resp.status_code >= 400:
            text = resp.text[:500].lower()  # classification only; never logged or re-raised
            if "balance" in text or "credit" in text or resp.status_code == 402:
                raise HostError("insufficient_balance")
            if "no available" in text or "not available" in text or "capacity" in text or "no instances" in text:
                raise HostError("no_capacity")
            log.warning("runpod_error status=%s", resp.status_code)
            raise HostError("error", f"http {resp.status_code}")
        if not resp.content:
            return None
        try:
            return resp.json()
        except ValueError:
            raise HostError("error", "invalid json") from None

    def _create_body(self, name: str, engine_key: str, gpu_id: str) -> dict[str, Any]:
        return {
            "name": name,
            "image": self._image,
            "gpu": {"id": gpu_id, "count": 1},  # v2 takes one GPU type per create; fallback is client-side
            "cloud": "SECURE",  # Community Cloud is never requested
            "mounts": {"network": [{"volumeId": self._volume, "path": "/workspace"}]},
            "ports": [f"{ENGINE_PORT}/http"],
            "env": {**self._env, "ENGINE_KEY": engine_key},
        }

    @staticmethod
    def _instance(obj: Any) -> HostInstance:
        if not isinstance(obj, dict) or not isinstance(obj.get("id"), str) or not POD_ID_RE.fullmatch(obj["id"]):
            raise HostError("error", "unexpected response")
        status = str(obj.get("status", "")).upper()
        rate = obj.get("cost")  # hourly USD; a missing or odd value stays None and the controller fails closed
        ok = isinstance(rate, (int, float)) and not isinstance(rate, bool) and math.isfinite(rate) and rate >= 0
        if status in ("EXITED", "TERMINATED"):
            state = "gone"
        elif status == "RUNNING":
            state = "running"
        else:  # PROVISIONING, STARTING, ERROR and anything unknown: still billable, never "gone"
            state = "starting"
        name = obj.get("name") if isinstance(obj.get("name"), str) else ""
        return HostInstance(
            obj["id"],
            name,
            state,
            url=proxy_url(obj["id"]) if state == "running" else None,
            rate_usd_h=float(rate) if ok else None,
        )

    async def create(self, name: str, engine_key: str) -> HostInstance:
        last: HostError | None = None
        for gpu_id in self._gpus:  # ordered preference; only "no capacity" moves on to the next type
            try:
                return self._instance(await self._call("POST", "/pods", json=self._create_body(name, engine_key, gpu_id)))
            except HostError as exc:
                if exc.kind != "no_capacity":
                    raise
                last = exc
        raise last or HostError("no_capacity")

    async def status(self, host_id: str) -> HostInstance:
        if not POD_ID_RE.fullmatch(host_id):
            raise HostError("error", "invalid pod id")
        obj = await self._call("GET", f"/pods/{host_id}", ok_missing=True)
        if obj is None:
            return HostInstance(host_id, "", "gone")
        return self._instance(obj)

    async def terminate(self, host_id: str) -> None:
        if not POD_ID_RE.fullmatch(host_id):
            raise HostError("error", "invalid pod id")
        await self._call("DELETE", f"/pods/{host_id}", ok_missing=True)

    async def list_named(self, prefix: str) -> list[HostInstance]:
        out: list[HostInstance] = []
        cursor: str | None = None
        for _ in range(MAX_LIST_PAGES):
            data = await self._call("GET", "/pods", params={"limit": 1000, **({"cursor": cursor} if cursor else {})})
            pods = data.get("pods") if isinstance(data, dict) else None
            if not isinstance(pods, list):
                raise HostError("error", "unexpected response")
            for obj in pods:
                if isinstance(obj, dict) and isinstance(obj.get("name"), str) and obj["name"].startswith(prefix):
                    inst = self._instance(obj)
                    if inst.state != "gone":
                        out.append(inst)
            page = data.get("pagination")
            cursor = page.get("nextCursor") if isinstance(page, dict) and page.get("hasNextPage") else None
            if not isinstance(cursor, str) or not cursor:
                return out
        raise HostError("error", "too many pages")  # fail loudly rather than miss an orphan
