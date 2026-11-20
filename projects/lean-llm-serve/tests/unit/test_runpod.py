"""RunPodHost over httpx.MockTransport only. The suite never reaches the provider."""

import json

import httpx
import pytest

from conftest import run
from lean_llm_serve.enginehost.base import HostError
from lean_llm_serve.enginehost.runpod import API_BASE, RunPodHost, proxy_url


def make(handler, **kw):
    seen: list[httpx.Request] = []

    def wrapped(request):
        seen.append(request)
        return handler(request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(wrapped))
    host = RunPodHost("rp-key", image="img@sha256:abc", network_volume_id="vol1", gpu_types=("A5000", "3090"),
                      extra_env={"MODEL_SHA256": "h"}, client=client, **kw)
    return host, seen


POD = {"id": "abc123", "name": "lls-d-aabbccdd", "desiredStatus": "RUNNING", "costPerHr": 0.49, "runtime": {"x": 1}}


def test_create_body_is_config_only_secure_cloud_and_key_in_env():
    host, seen = make(lambda r: httpx.Response(201, json={**POD, "runtime": None}))
    inst = run(host.create("lls-d-aabbccdd", "ENGINEKEY"))
    req = seen[0]
    assert req.method == "POST" and str(req.url) == API_BASE + "/pods" and req.headers["authorization"] == "Bearer rp-key"
    body = json.loads(req.content)
    assert body["cloudType"] == "SECURE" and body["networkVolumeId"] == "vol1" and body["imageName"] == "img@sha256:abc"
    assert body["gpuTypeIds"] == ["NVIDIA RTX A5000", "NVIDIA GeForce RTX 3090"] and body["gpuTypePriority"] == "custom"
    assert body["env"]["ENGINE_KEY"] == "ENGINEKEY" and body["env"]["MODEL_SHA256"] == "h"
    assert inst.state == "starting" and inst.url is None and inst.rate_usd_h == 0.49


def test_running_pod_url_is_built_from_the_pod_id_only():
    host, _ = make(lambda r: httpx.Response(200, json={**POD, "url": "https://evil.example"}))
    inst = run(host.status("abc123"))
    assert inst.state == "running" and inst.url == "https://abc123-8080.proxy.runpod.net" == proxy_url("abc123")


def test_missing_pod_is_gone_and_terminate_is_idempotent():
    host, seen = make(lambda r: httpx.Response(404))
    assert run(host.status("abc123")).state == "gone"
    run(host.terminate("abc123"))
    assert seen[-1].method == "DELETE" and seen[-1].url.path == "/v1/pods/abc123"


def test_invalid_pod_id_never_reaches_the_network():
    host, seen = make(lambda r: httpx.Response(200, json=POD))
    for call in (host.status, host.terminate):
        with pytest.raises(HostError):
            run(call("../../billing"))
    assert not seen
    with pytest.raises(HostError):
        proxy_url("A/B")


def test_list_filters_by_prefix_and_skips_gone():
    pods = [POD, {**POD, "id": "zzz", "name": "other-pod"}, {**POD, "id": "ggg", "desiredStatus": "TERMINATED"}]
    host, seen = make(lambda r: httpx.Response(200, json=pods))
    got = run(host.list_named("lls-d-"))
    assert [i.host_id for i in got] == ["abc123"] and seen[0].method == "GET"


@pytest.mark.parametrize(
    "status,text,kind",
    [(401, "", "unauthorized"), (500, "There are no available instances", "no_capacity"),
     (400, "insufficient balance", "insufficient_balance"), (500, "boom", "error")],
)
def test_error_classification(status, text, kind):
    host, _ = make(lambda r: httpx.Response(status, text=text))
    with pytest.raises(HostError) as e:
        run(host.create("n", "k"))
    assert e.value.kind == kind and "rp-key" not in str(e.value)


def test_transport_error_is_ambiguous_host_error():
    def boom(request):
        raise httpx.ReadTimeout("t")

    host, _ = make(boom)
    with pytest.raises(HostError) as e:
        run(host.create("n", "k"))
    assert e.value.kind == "error"


def test_only_pod_endpoints_on_the_fixed_host_are_called():
    def handler(r):
        return httpx.Response(200, json=[POD] if r.method == "GET" and r.url.path == "/v1/pods" else POD)

    host, seen = make(handler)
    run(host.create("n", "k"))
    run(host.status("abc123"))
    run(host.terminate("abc123"))
    run(host.list_named("p"))
    assert {r.url.host for r in seen} == {"rest.runpod.io"} and all(r.url.path.startswith("/v1/pods") for r in seen)


def test_default_client_ignores_proxy_and_netrc_environment_and_redirects():
    host = RunPodHost("rp-key", image="i", network_volume_id="v", gpu_types=("A5000",))
    assert host._client.trust_env is False and host._client.follow_redirects is False
