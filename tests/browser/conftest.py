"""Shared session-scoped live API + Vite dev server fixture for Playwright tests."""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _read_log_tail(log_file: tempfile._TemporaryFileWrapper[str]) -> str:
    try:
        log_file.seek(0)
        return log_file.read().strip()[-2000:]
    except Exception:
        return ""


def _wait_http(
    url: str,
    proc: subprocess.Popen[str],
    log_file: tempfile._TemporaryFileWrapper[str],
    label: str,
    timeout: float = 25.0,
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rc = proc.poll()
        if rc is not None:
            tail = _read_log_tail(log_file)
            raise RuntimeError(
                f"{label} exited early with code {rc} while waiting for {url}.\n{tail}"
            )
        try:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                if resp.status < 500:
                    return
        except Exception:
            time.sleep(0.2)
    raise TimeoutError(f"Timed out waiting for {label} at {url}")


@contextmanager
def _live_servers(production_dir: Path | None = None):
    api_port = _free_port()
    web_port = _free_port()

    backend_env = os.environ.copy()
    backend_env["PYTHONPATH"] = str(ROOT / "backend" / "src")
    backend_env["ALLOWED_ORIGIN"] = f"http://127.0.0.1:{web_port}"
    backend_env.setdefault("NIYOJAN_AUTH_MODE", "test")
    backend_env.setdefault("NIYOJAN_TEST_AUTH_SECRET", "niyojan-local-test-auth-secret")

    backend_log = tempfile.TemporaryFile(mode="w+", encoding="utf-8")
    web_log = tempfile.TemporaryFile(mode="w+", encoding="utf-8")

    backend_args = [sys.executable, "-m", "local_server", "--host", "127.0.0.1", "--port", str(api_port)]

    web_env = os.environ.copy()
    web_env["VITE_DEV_API_TARGET"] = f"http://127.0.0.1:{api_port}"

    npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
    # Own the Vite process directly so cleanup and exit checks track the listener.
    vite_cli = ROOT / "web" / "node_modules" / "vite" / "bin" / "vite.js"
    web_args = ["node", str(vite_cli)]
    if production_dir is not None:
        subprocess.run(
            [npm_cmd, "run", "build", "--", "--outDir", str(production_dir)],
            cwd=str(ROOT / "web"),
            env=web_env,
            check=True,
        )
        web_args += ["preview", "--outDir", str(production_dir)]
    backend_proc = subprocess.Popen(
        backend_args,
        cwd=str(ROOT),
        env=backend_env,
        stdout=subprocess.DEVNULL,
        stderr=backend_log,
        text=True,
    )

    web_proc = subprocess.Popen(
        [*web_args, "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"],
        cwd=str(ROOT / "web"),
        env=web_env,
        stdout=web_log,
        stderr=subprocess.STDOUT,
        text=True,
    )

    try:
        _wait_http(
            f"http://127.0.0.1:{web_port}/",
            web_proc,
            web_log,
            "Vite dev server",
            timeout=25.0,
        )
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            rc = backend_proc.poll()
            if rc is not None:
                tail = _read_log_tail(backend_log)
                raise RuntimeError(f"local_server exited early with code {rc}.\n{tail}")
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{api_port}/v1/rounds/not-a-uuid", timeout=1.0)
            except urllib.error.HTTPError as e:
                if e.code in (400, 401):
                    break
            except Exception:
                time.sleep(0.2)
        else:
            raise TimeoutError(f"Timed out waiting for local_server on port {api_port}")
        yield f"http://127.0.0.1:{web_port}"
    finally:
        for label, proc, log in (("Vite", web_proc, web_log), ("API", backend_proc, backend_log)):
            if proc.poll() is not None:
                print(f"{label} exited during browser tests with code {proc.returncode}:\n{_read_log_tail(log)}", file=sys.stderr)
        for proc in (web_proc, backend_proc):
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        backend_log.close()
        web_log.close()


@pytest.fixture(scope="session")
def live_servers():
    with _live_servers() as base_url:
        yield base_url


@pytest.fixture(scope="session")
def production_servers(tmp_path_factory: pytest.TempPathFactory):
    production_dir = tmp_path_factory.mktemp("offline-web")
    with _live_servers(production_dir) as base_url:
        yield base_url
