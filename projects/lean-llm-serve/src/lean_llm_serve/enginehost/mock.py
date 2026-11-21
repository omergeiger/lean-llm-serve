"""MockHost: scripted engine host for tests and local runs. No network, driven by an injected Clock."""

from __future__ import annotations

import itertools

from ..clock import Clock
from .base import HostError, HostInstance


class MockHost:
    def __init__(
        self,
        clock: Clock,
        *,
        ready_after_s: float = 0.0,
        rate_usd_h: float = 0.49,
        url: str = "http://mock-engine.invalid",
        create_failures: list[HostError] | None = None,
        terminate_failures: int = 0,
        create_lands_despite_error: bool = False,
    ) -> None:
        self.clock = clock
        self.ready_after_s = ready_after_s
        self.rate_usd_h = rate_usd_h
        self.url = url
        self.create_failures = list(create_failures or [])  # raised one per create call, in order
        self.terminate_failures = terminate_failures  # next N terminate calls raise
        self.create_lands_despite_error = create_lands_despite_error  # ambiguous create: pod exists anyway
        self.pods: dict[str, dict] = {}  # host_id -> {name, key, created, gone}
        self.calls: list[tuple[str, str]] = []  # (verb, argument), for assertions
        self._ids = itertools.count(1)

    def _make(self, name: str, key: str) -> str:
        host_id = f"mockpod{next(self._ids)}"
        self.pods[host_id] = {"name": name, "key": key, "created": self.clock.now(), "gone": False}
        return host_id

    def _instance(self, host_id: str) -> HostInstance:
        pod = self.pods.get(host_id)
        if pod is None or pod["gone"]:
            return HostInstance(host_id, pod["name"] if pod else "", "gone")
        running = self.clock.now() - pod["created"] >= self.ready_after_s
        return HostInstance(
            host_id,
            pod["name"],
            "running" if running else "starting",
            url=self.url if running else None,
            rate_usd_h=self.rate_usd_h,
        )

    @property
    def live(self) -> list[str]:
        return [h for h, p in self.pods.items() if not p["gone"]]

    def lose(self, host_id: str) -> None:
        """Simulate the provider killing the host (failure, balance at zero)."""
        self.pods[host_id]["gone"] = True

    def add_foreign(self, name: str) -> str:
        """A host the gateway does not track (orphan or somebody else's)."""
        return self._make(name, "")

    async def create(self, name: str, engine_key: str) -> HostInstance:
        self.calls.append(("create", name))
        if self.create_failures:
            err = self.create_failures.pop(0)
            if self.create_lands_despite_error:
                self._make(name, engine_key)
            raise err
        return self._instance(self._make(name, engine_key))

    async def status(self, host_id: str) -> HostInstance:
        self.calls.append(("status", host_id))
        return self._instance(host_id)

    async def terminate(self, host_id: str) -> None:
        self.calls.append(("terminate", host_id))
        if self.terminate_failures > 0:
            self.terminate_failures -= 1
            raise HostError("error", "scripted terminate failure")
        if host_id in self.pods:
            self.pods[host_id]["gone"] = True

    async def list_named(self, prefix: str) -> list[HostInstance]:
        self.calls.append(("list", prefix))
        return [self._instance(h) for h, p in self.pods.items() if not p["gone"] and p["name"].startswith(prefix)]
