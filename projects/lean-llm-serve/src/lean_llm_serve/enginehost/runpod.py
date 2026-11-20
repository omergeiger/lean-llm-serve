"""RunPodHost: thin RunPod REST adapter (httpx). Never constructed or called by the test suite
except over `httpx.MockTransport`.

Credential scope (D1, S19): the key is a RunPod *restricted* key that the operator creates with
Pod read/write only (no billing, templates, volumes, endpoints or team access). This class only
ever calls `POST /pods`, `GET /pods`, `GET /pods/{id}` and `DELETE /pods/{id}` on the one fixed API
host. The engine URL is built from the validated pod id and a fixed proxy pattern, never from a
response field (S15).

Field names (RunPod REST API v1: name, imageName, gpuTypeIds, gpuTypePriority, cloudType,
networkVolumeId, volumeMountPath, ports, env, costPerHr, desiredStatus) come from the provider's
published API and have NOT yet been verified against live docs from this environment: see the
open item in the cycle 11 report. They are isolated in `_create_body` and `_instance`.
"""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx

from .base import HostError, HostInstance

log = logging.getLogger("lean_llm_serve.runpod")

API_BASE = "https://rest.runpod.io/v1"  # fixed: not configurable, so a bad env var cannot redirect the key
ENGINE_PORT = 8080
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

    async def _call(self, method: str, path: str, *, json: Any = None, ok_missing: bool = False) -> Any:
        try:
            resp = await self._client.request(
                method, API_BASE + path, json=json, headers=self._headers, timeout=30.0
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

    def _create_body(self, name: str, engine_key: str) -> dict[str, Any]:
        return {
            "name": name,
            "imageName": self._image,
            "gpuTypeIds": self._gpus,
            "gpuTypePriority": "custom",  # honor our order: A5000, then 3090, A40, L4
            "gpuCount": 1,
            "cloudType": "SECURE",  # Community Cloud is never requested
            "networkVolumeId": self._volume,
            "volumeMountPath": "/workspace",
            "ports": [f"{ENGINE_PORT}/http"],
            "env": {**self._env, "ENGINE_KEY": engine_key},
        }

    def _instance(self, obj: Any) -> HostInstance:
        if not isinstance(obj, dict) or not isinstance(obj.get("id"), str) or not POD_ID_RE.fullmatch(obj["id"]):
            raise HostError("error", "unexpected response")
        status = str(obj.get("desiredStatus", "")).upper()
        rate = obj.get("costPerHr")
        rate = float(rate) if isinstance(rate, (int, float)) and not isinstance(rate, bool) else None
        if status in ("EXITED", "TERMINATED"):
            state = "gone"
        elif status == "RUNNING" and obj.get("runtime"):  # runtime appears once the container is up
            state = "running"
        else:
            state = "starting"
        name = obj.get("name") if isinstance(obj.get("name"), str) else ""
        return HostInstance(obj["id"], name, state, url=proxy_url(obj["id"]) if state == "running" else None,
                            rate_usd_h=rate)

    async def create(self, name: str, engine_key: str) -> HostInstance:
        return self._instance(await self._call("POST", "/pods", json=self._create_body(name, engine_key)))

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
        data = await self._call("GET", "/pods")
        if not isinstance(data, list):
            raise HostError("error", "unexpected response")
        out = []
        for obj in data:
            if isinstance(obj, dict) and isinstance(obj.get("name"), str) and obj["name"].startswith(prefix):
                inst = self._instance(obj)
                if inst.state != "gone":
                    out.append(inst)
        return out
