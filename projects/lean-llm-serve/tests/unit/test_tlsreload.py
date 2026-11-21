"""tlsreload: key permissions, in-place reload on file change, failed reload keeps the old cert, selfsigned."""

import os
import shutil
import socket
import ssl
import subprocess
import threading

import pytest

from conftest import make_settings
from lean_llm_serve.tlsreload import CertReloader, TLSError, build_reloader, check_key_file, generate_selfsigned

pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl CLI not available")


def _make(dirpath, name, cn):
    cert, key = str(dirpath / f"{name}.crt"), str(dirpath / f"{name}.key")
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:prime256v1",
            "-nodes",
            "-keyout",
            key,
            "-out",
            cert,
            "-days",
            "2",
            "-subj",
            f"/CN={cn}",
            "-addext",
            "subjectAltName=DNS:localhost,IP:127.0.0.1",
        ],
        check=True,
        capture_output=True,
    )
    os.chmod(key, 0o600)
    return cert, key


def _served_cert_der(ctx, _unused=0):
    """Handshake against a one-shot TLS server using ctx; return the DER cert a client receives."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def serve():
        conn, _ = srv.accept()
        try:
            with ctx.wrap_socket(conn, server_side=True):
                pass
        except ssl.SSLError:
            pass

    t = threading.Thread(target=serve)
    t.start()
    cctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    cctx.check_hostname = False
    cctx.verify_mode = ssl.CERT_NONE
    with socket.create_connection(("127.0.0.1", srv.getsockname()[1])) as raw, cctx.wrap_socket(raw) as tls:
        der = tls.getpeercert(binary_form=True)
    t.join()
    srv.close()
    return der


def _der(cert_path):
    return ssl.PEM_cert_to_DER_cert(open(cert_path).read())


def test_loads_and_serves(tmp_path):
    cert, key = _make(tmp_path, "a", "a")
    r = CertReloader(cert, key)
    assert _served_cert_der(r.context, 0) == _der(cert)


def test_reload_swaps_cert_in_live_context(tmp_path):
    cert_a, key_a = _make(tmp_path, "a", "a")
    cert_b, key_b = _make(tmp_path, "b", "b")
    live_c, live_k = str(tmp_path / "live.crt"), str(tmp_path / "live.key")
    shutil.copy(cert_a, live_c)
    shutil.copy(key_a, live_k)
    os.chmod(live_k, 0o600)
    r = CertReloader(live_c, live_k)
    ctx = r.context
    assert r.poll() is False  # nothing changed
    shutil.copy(key_b, live_k)
    shutil.copy(cert_b, live_c)
    os.utime(live_c, ns=(1, 2_000_000_000_000_000_000))
    assert r.poll() is True
    assert r.context is ctx
    assert _served_cert_der(ctx, 0) == _der(cert_b)
    assert r.reloads == 1
    assert r.poll() is False


def test_failed_reload_keeps_old_cert_and_logs(tmp_path, caplog):
    cert_a, key_a = _make(tmp_path, "a", "a")
    cert_b, _ = _make(tmp_path, "b", "b")
    live_c, live_k = str(tmp_path / "live.crt"), str(tmp_path / "live.key")
    shutil.copy(cert_a, live_c)
    shutil.copy(key_a, live_k)
    os.chmod(live_k, 0o600)
    r = CertReloader(live_c, live_k)
    shutil.copy(cert_b, live_c)  # cert B with key A: mismatched pair
    os.utime(live_c, ns=(1, 3_000_000_000_000_000_000))
    with caplog.at_level("ERROR", logger="lean_llm_serve.tls"):
        assert r.poll() is False
    assert "keeping the previous certificate" in caplog.text
    assert _served_cert_der(r.context, 0) == _der(cert_a)
    assert r.poll() is False  # not retried until the files change again
    assert r.reloads == 0


def test_garbage_cert_on_reload_keeps_old(tmp_path):
    cert, key = _make(tmp_path, "a", "a")
    r = CertReloader(cert, key)
    with open(cert, "w") as fh:
        fh.write("not a certificate")
    assert r.poll() is False
    assert _served_cert_der(r.context, 0)  # still serves (the old cert)


def test_startup_fails_closed(tmp_path):
    cert, key = _make(tmp_path, "a", "a")
    open(cert, "w").write("junk")
    with pytest.raises(TLSError):
        CertReloader(cert, key)
    with pytest.raises(TLSError):
        CertReloader(str(tmp_path / "missing.crt"), str(tmp_path / "missing.key"))


def test_key_readable_by_group_or_other_refused(tmp_path):
    cert, key = _make(tmp_path, "a", "a")
    for mode in (0o640, 0o604, 0o644):
        os.chmod(key, mode)
        with pytest.raises(TLSError, match="group or other"):
            check_key_file(key)
        with pytest.raises(TLSError):
            CertReloader(cert, key)
    os.chmod(key, 0o400)
    CertReloader(cert, key)


def test_reload_refuses_key_made_group_readable(tmp_path):
    cert, key = _make(tmp_path, "a", "a")
    r = CertReloader(cert, key)
    os.chmod(key, 0o644)
    os.utime(key, ns=(1, 4_000_000_000_000_000_000))
    assert r.poll() is False
    assert r.reloads == 0


def test_selfsigned_generates_0600_key_and_loads(tmp_path):
    cert, key = generate_selfsigned(str(tmp_path / "tls"), "example.test")
    assert os.stat(key).st_mode & 0o777 == 0o600
    CertReloader(cert, key)


def test_build_reloader_modes(tmp_path):
    assert build_reloader(make_settings(TLS_MODE="off")) is None
    with pytest.raises(TLSError, match="requires TLS_CERT_FILE"):
        build_reloader(make_settings(TLS_MODE="ip-acme"))
    cert, key = _make(tmp_path, "a", "a")
    assert build_reloader(make_settings(TLS_MODE="ip-acme", TLS_CERT_FILE=cert, TLS_KEY_FILE=key)) is not None
    assert build_reloader(make_settings(TLS_MODE="selfsigned", DATA_DIR=str(tmp_path / "d"))) is not None


def test_selfsigned_hostname_is_validated_not_injected(tmp_path):
    for bad in ("a.test,IP:10.0.0.1", "x$(id)", "$ENV::HOME", "a b", "fe80::1%eth0", "-x", "a..b", "x\ny"):
        with pytest.raises(TLSError, match="TLS_HOSTNAME"):
            generate_selfsigned(str(tmp_path / "tls"), bad)
    cert, key = generate_selfsigned(str(tmp_path / "tls"), "2001:db8::1")
    CertReloader(cert, key)
    cert, key = generate_selfsigned(str(tmp_path / "tls"), "gw-1.example.test")
    out = subprocess.run(
        ["openssl", "x509", "-in", cert, "-noout", "-ext", "subjectAltName"], capture_output=True, text=True, check=True
    ).stdout
    assert "gw-1.example.test" in out and "10.0.0.1" not in out


def test_selfsigned_replaces_a_loose_existing_key(tmp_path):
    d = tmp_path / "tls"
    d.mkdir()
    (d / "selfsigned.key").write_text("old")
    os.chmod(d / "selfsigned.key", 0o644)
    _, key = generate_selfsigned(str(d))
    assert os.stat(key).st_mode & 0o777 == 0o600


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_server_context_minimum_is_tls12(tmp_path):
    cert, key = _make(tmp_path, "a", "a")
    assert CertReloader(cert, key).context.minimum_version >= ssl.TLSVersion.TLSv1_2
    # a TLS 1.1-only client cannot connect
    cctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    cctx.check_hostname = False
    cctx.verify_mode = ssl.CERT_NONE
    try:
        cctx.maximum_version = ssl.TLSVersion.TLSv1_1
    except ValueError:
        pytest.skip("TLS 1.1 not supported by this OpenSSL build")
    with pytest.raises((ssl.SSLError, OSError)):
        _served_cert_der_with(CertReloader(cert, key).context, cctx)


def _served_cert_der_with(ctx, cctx):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def serve():
        conn, _ = srv.accept()
        try:
            with ctx.wrap_socket(conn, server_side=True):
                pass
        except (ssl.SSLError, OSError):
            pass

    t = threading.Thread(target=serve)
    t.start()
    try:
        with socket.create_connection(("127.0.0.1", srv.getsockname()[1])) as raw, cctx.wrap_socket(raw):
            pass
    finally:
        t.join()
        srv.close()


def test_logs_carry_no_key_material(tmp_path, caplog):
    cert, key = _make(tmp_path, "a", "a")
    secret = open(key).read().splitlines()[1]
    r = CertReloader(cert, key)
    open(cert, "w").write("junk")
    with caplog.at_level("DEBUG", logger="lean_llm_serve.tls"):
        r.poll()
        with pytest.raises(TLSError) as ei:
            CertReloader(cert, key)
    assert secret not in caplog.text and secret not in str(ei.value)
