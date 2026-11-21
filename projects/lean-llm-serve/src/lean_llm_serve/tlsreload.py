"""TLS context for the listener (ADR-0003, S4): load cert/key, reload them in place when the files change.

Stdlib only (`ssl`, `os`). One live `ssl.SSLContext` is handed to uvicorn; `CertReloader.poll()` (called by a
small daemon thread) swaps a renewed certificate into it, so a Let's Encrypt renewal needs no restart.

Fail closed: a key file readable by group/other, a missing or unparsable file, or a cert/key mismatch is a
`TLSError`. At startup that stops the service; at reload it keeps the old certificate and logs.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import re
import shutil
import ssl
import stat
import subprocess
import threading
from collections.abc import Callable

log = logging.getLogger("lean_llm_serve.tls")

RELOAD_POLL_S = 60.0


class TLSError(Exception):
    """Invalid TLS material or configuration. Messages never contain key material."""


def check_key_file(path: str) -> None:
    """The private key must be a regular file not accessible by group or other (S4: 0600)."""
    try:
        st = os.stat(path)
    except OSError:
        raise TLSError("TLS_KEY_FILE: cannot read the file") from None
    if not stat.S_ISREG(st.st_mode):
        raise TLSError("TLS_KEY_FILE: must be a regular file")
    if st.st_mode & 0o077:
        raise TLSError("TLS_KEY_FILE: file must not be readable by group or other (chmod 600)")


def _server_context() -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


def _load_chain(ctx: ssl.SSLContext, cert_file: str, key_file: str) -> None:
    check_key_file(key_file)
    try:
        ctx.load_cert_chain(cert_file, key_file)
    except (ssl.SSLError, OSError):
        raise TLSError(
            "TLS_CERT_FILE/TLS_KEY_FILE: cannot load the certificate and key (missing, unparsable or not a matching pair)"
        ) from None


def _stamp(*paths: str) -> tuple[tuple[int, int, int], ...]:
    out = []
    for p in paths:
        st = os.stat(p)
        out.append((st.st_mtime_ns, st.st_size, st.st_ino))
    return tuple(out)


class CertReloader:
    """Owns the live context; `poll()` reloads it when the cert or key file changed."""

    def __init__(self, cert_file: str, key_file: str) -> None:
        self.cert_file = cert_file
        self.key_file = key_file
        self.context = _server_context()
        _load_chain(self.context, cert_file, key_file)  # raises: startup fails closed
        self._stamp = _stamp(cert_file, key_file)
        self.reloads = 0

    def poll(self) -> bool:
        """Reload if a file changed. True when the live context now holds new material."""
        try:
            stamp = _stamp(self.cert_file, self.key_file)
        except OSError:
            log.error("tls reload skipped: cert or key file missing; keeping the previous certificate")
            return False
        if stamp == self._stamp:
            return False
        try:
            # Validate in a scratch context first: a failed load into the live one could leave a
            # new cert paired with the old key.
            _load_chain(_server_context(), self.cert_file, self.key_file)
            _load_chain(self.context, self.cert_file, self.key_file)
        except TLSError as exc:
            self._stamp = stamp  # do not retry (and re-log) every poll until the files change again
            log.error("tls reload failed, keeping the previous certificate: %s", exc)
            return False
        self._stamp = stamp
        self.reloads += 1
        log.info("tls certificate reloaded")
        return True

    def start_watcher(self, interval_s: float = RELOAD_POLL_S) -> Callable[[], None]:
        """Poll in a daemon thread; returns a stop function."""
        stop = threading.Event()

        def run() -> None:
            while not stop.wait(interval_s):
                try:
                    self.poll()
                except Exception:  # never let the watcher die; the old certificate keeps serving
                    log.exception("tls watcher error")

        threading.Thread(target=run, name="tls-reload", daemon=True).start()
        return stop.set


_LABEL = r"[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
_DNS_NAME = re.compile(rf"(?=.{{1,253}}$){_LABEL}(\.{_LABEL})*")


def _san_entry(hostname: str) -> str:
    """One `IP:` or `DNS:` subjectAltName entry. The value is placed in an openssl config-style string, where
    `,` starts a new entry and `$` expands variables, so only a plain IP or DNS name is accepted."""
    if "%" not in hostname:
        try:
            return "IP:" + str(ipaddress.ip_address(hostname))
        except ValueError:
            pass
    if _DNS_NAME.fullmatch(hostname):
        return "DNS:" + hostname
    raise TLSError("TLS_HOSTNAME: must be a plain DNS name or IP address")


def generate_selfsigned(directory: str, hostname: str = "") -> tuple[str, str]:
    """Create a short-lived self-signed cert and a 0600 key in `directory` (local/dev only) via the openssl CLI.

    The stdlib cannot create certificates and a crypto dependency is not worth it for dev mode. The command is
    run without a shell with a fixed argument list; `hostname` is validated and appears only inside the
    subjectAltName value.
    """
    san = "DNS:localhost,IP:127.0.0.1,IP:::1" + ("," + _san_entry(hostname) if hostname else "")
    exe = shutil.which("openssl")
    if exe is None:
        raise TLSError("TLS_MODE=selfsigned needs the openssl command; install it or provide TLS_CERT_FILE/TLS_KEY_FILE")
    os.makedirs(directory, mode=0o700, exist_ok=True)
    os.chmod(directory, 0o700)
    cert, key = os.path.join(directory, "selfsigned.crt"), os.path.join(directory, "selfsigned.key")
    for old in (cert, key):  # never write the new key into a pre-existing file with looser permissions
        try:
            os.unlink(old)
        except FileNotFoundError:
            pass
    old_umask = os.umask(0o077)
    try:
        subprocess.run(
            [
                exe,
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
                "30",
                "-subj",
                "/CN=lean-llm-serve-dev",
                "-addext",
                "subjectAltName=" + san,
            ],
            check=True,
            capture_output=True,
            timeout=30,
            stdin=subprocess.DEVNULL,
        )
    except (subprocess.SubprocessError, OSError):
        raise TLSError("TLS_MODE=selfsigned: openssl could not generate a certificate") from None
    finally:
        os.umask(old_umask)
    os.chmod(key, 0o600)
    return cert, key


def build_reloader(settings) -> CertReloader | None:
    """None for TLS_MODE=off; otherwise a loaded CertReloader (raises TLSError)."""
    mode = settings.tls_mode
    if mode == "off":
        return None
    if mode == "selfsigned":
        log.warning(
            "TLS_MODE=selfsigned: dev/fallback only; the certificate is new at every start, lasts 30 days "
            "and is not renewed, and clients must trust it explicitly (never disable verification)"
        )
        cert, key = generate_selfsigned(os.path.join(os.path.expanduser(settings.data_dir), "tls"), settings.tls_hostname)
    else:  # ip-acme, hostname-acme: files written by the renewal job
        if not settings.tls_cert_file or not settings.tls_key_file:
            raise TLSError(f"TLS_MODE={mode} requires TLS_CERT_FILE and TLS_KEY_FILE")
        cert, key = os.path.expanduser(settings.tls_cert_file), os.path.expanduser(settings.tls_key_file)
    return CertReloader(cert, key)
