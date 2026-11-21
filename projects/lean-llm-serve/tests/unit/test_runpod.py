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
    host = RunPodHost(
        "rp-key",
        image="img@sha256:abc",
        network_volume_id="vol1",
        gpu_types=("A5000", "3090"),
        extra_env={"MODEL_SHA256": "h"},
        client=client,
        **kw,
    )
    return host, seen


POD = {"id": "abc123", "name": "lls-d-aabbccdd", "status": "RUNNING", "cost": 0.49, "runtime": {"uptime": 1}}


def test_create_body_is_config_only_secure_cloud_and_key_in_env():
    host, seen = make(lambda r: httpx.Response(201, json={**POD, "status": "STARTING", "runtime": None}))
    inst = run(host.create("lls-d-aabbccdd", "ENGINEKEY"))
    req = seen[0]
    assert req.method == "POST" and str(req.url) == API_BASE + "/pods" and req.headers["authorization"] == "Bearer rp-key"
    body = json.loads(req.content)
    assert body["cloud"] == "SECURE" and body["image"] == "img@sha256:abc"
    assert body["mounts"] == {"network": [{"volumeId": "vol1", "path": "/workspace"}]}
    assert body["gpu"] == {"id": "NVIDIA RTX A5000", "count": 1} and body["ports"] == ["8080/http"]
    assert not {"imageName", "gpuTypeIds", "cloudType", "desiredStatus", "costPerHr"} & set(body)  # retired v1 names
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
    assert seen[-1].method == "DELETE" and seen[-1].url.path == "/v2/pods/abc123"


def test_invalid_pod_id_never_reaches_the_network():
    host, seen = make(lambda r: httpx.Response(200, json=POD))
    for call in (host.status, host.terminate):
        with pytest.raises(HostError):
            run(call("../../billing"))
    assert not seen
    with pytest.raises(HostError):
        proxy_url("A/B")


def test_list_filters_by_prefix_and_skips_gone():
    pods = [POD, {**POD, "id": "zzz", "name": "other-pod"}, {**POD, "id": "ggg", "status": "TERMINATED"}]
    host, seen = make(
        lambda r: httpx.Response(200, json={"pods": pods, "pagination": {"hasNextPage": False, "nextCursor": None}})
    )
    got = run(host.list_named("lls-d-"))
    assert [i.host_id for i in got] == ["abc123"] and seen[0].method == "GET"


@pytest.mark.parametrize(
    "status,text,kind",
    [
        (401, "", "unauthorized"),
        (500, "There are no available instances", "no_capacity"),
        (400, "insufficient balance", "insufficient_balance"),
        (500, "boom", "error"),
    ],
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
        return httpx.Response(200, json={"pods": [POD]} if r.method == "GET" and r.url.path == "/v2/pods" else POD)

    host, seen = make(handler)
    run(host.create("n", "k"))
    run(host.status("abc123"))
    run(host.terminate("abc123"))
    run(host.list_named("p"))
    assert {r.url.host for r in seen} == {"api.runpod.io"} and all(r.url.path.startswith("/v2/pods") for r in seen)


def test_default_client_ignores_proxy_and_netrc_environment_and_redirects():
    host = RunPodHost("rp-key", image="i", network_volume_id="v", gpu_types=("A5000",))
    assert host._client.trust_env is False and host._client.follow_redirects is False


def test_terminate_accepts_204_and_404_and_surfaces_other_failures():
    host, seen = make(lambda r: httpx.Response(204))
    run(host.terminate("abc123"))
    run(host.terminate("abc123"))  # repeat is fine
    assert [r.method for r in seen] == ["DELETE", "DELETE"]
    host, _ = make(lambda r: httpx.Response(500, text="boom"))
    with pytest.raises(HostError):
        run(host.terminate("abc123"))


@pytest.mark.parametrize("cost", [None, "0.4", True, -1])
def test_missing_or_odd_rate_is_reported_as_unknown(cost):
    host, _ = make(lambda r: httpx.Response(200, json={**POD, "cost": cost}))
    assert run(host.status("abc123")).rate_usd_h is None


@pytest.mark.parametrize(
    "status,state",
    [
        ("PROVISIONING", "starting"),
        ("STARTING", "starting"),
        ("ERROR", "starting"),
        ("RUNNING", "running"),
        ("EXITED", "gone"),
        ("TERMINATED", "gone"),
        ("SOMETHING_NEW", "starting"),
    ],
)
def test_status_mapping_never_calls_an_unknown_or_error_pod_gone(status, state):
    host, _ = make(lambda r: httpx.Response(200, json={**POD, "status": status}))
    assert run(host.status("abc123")).state == state


def test_create_falls_back_down_the_gpu_list_only_on_no_capacity():
    tried = []

    def handler(r):
        gpu = json.loads(r.content)["gpu"]["id"]
        tried.append(gpu)
        if gpu == "NVIDIA RTX A5000":
            return httpx.Response(400, text="There are no available instances")
        return httpx.Response(201, json=POD)

    host, _ = make(handler)
    assert run(host.create("n", "k")).host_id == "abc123"
    assert tried == ["NVIDIA RTX A5000", "NVIDIA GeForce RTX 3090"]


def test_create_stops_on_other_errors_and_reports_no_capacity_when_exhausted():
    tried = []

    def handler(r):
        tried.append(1)
        return httpx.Response(402, text="x")

    host, _ = make(handler)
    with pytest.raises(HostError) as e:
        run(host.create("n", "k"))
    assert e.value.kind == "insufficient_balance" and len(tried) == 1
    host, seen = make(lambda r: httpx.Response(400, text="no available instances"))
    with pytest.raises(HostError) as e:
        run(host.create("n", "k"))
    assert e.value.kind == "no_capacity" and len(seen) == 2


def test_list_follows_pagination_and_rejects_unexpected_shapes():
    pages = {
        None: {"pods": [POD], "pagination": {"hasNextPage": True, "nextCursor": "c2"}},
        "c2": {"pods": [{**POD, "id": "def456"}], "pagination": {"hasNextPage": False, "nextCursor": None}},
    }
    host, seen = make(lambda r: httpx.Response(200, json=pages[r.url.params.get("cursor")]))
    assert [i.host_id for i in run(host.list_named("lls-d-"))] == ["abc123", "def456"] and len(seen) == 2
    host, _ = make(lambda r: httpx.Response(200, json=[POD]))  # v1 bare list is not accepted
    with pytest.raises(HostError):
        run(host.list_named("lls-d-"))
    host, _ = make(lambda r: httpx.Response(200, json={"pods": [], "pagination": {"hasNextPage": True, "nextCursor": "x"}}))
    with pytest.raises(HostError):  # never silently miss an orphan
        run(host.list_named("lls-d-"))


def test_pod_id_with_unexpected_characters_in_a_response_is_rejected():
    host, _ = make(lambda r: httpx.Response(200, json={**POD, "id": "../x"}))
    with pytest.raises(HostError):
        run(host.status("abc123"))


def test_no_secret_reaches_logs_or_errors(caplog):
    caplog.set_level("DEBUG")
    host, _ = make(lambda r: httpx.Response(500, text="rp-key ENGINEKEY leaked in body"))
    with pytest.raises(HostError) as e:
        run(host.create("n", "ENGINEKEY"))
    assert "rp-key" not in str(e.value) and "ENGINEKEY" not in str(e.value)
    assert "rp-key" not in caplog.text and "ENGINEKEY" not in caplog.text
