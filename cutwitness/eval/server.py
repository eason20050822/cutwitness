"""A single isolated llama.cpp process, or a caller-owned loopback endpoint."""

from __future__ import annotations

import hashlib
import os
import secrets
import shutil
import signal
import socket
import subprocess
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx

MODEL = "qwen2.5-coder-7b-instruct-q4_k_m"
WEIGHTS_SHA256 = "509287f78cb4d4cf6b3843734733b914b2c158e43e22a7f4bf5e963800894d3c"
HOST = "127.0.0.1"
SAMPLING = {"temperature": 0, "seed": 0, "max_tokens": 24, "stream": False}
_EXE = "llama-server.exe" if os.name == "nt" else "llama-server"


def _digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(4 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _locate(path: Path | None, env: str, filename: str) -> Path:
    explicit = path or os.environ.get(env)
    if explicit:
        return Path(explicit).expanduser().resolve(strict=True)
    roots = (Path.cwd(), Path(__file__).resolve().parents[2])
    for root in roots:
        for folder in (root / ".local", root / ".local/hop", root.parent / ".local/hop"):
            for sub in ("", "models", "llama"):
                candidate = folder / sub / filename
                if candidate.is_file():
                    return candidate.resolve()
    if filename == _EXE and (binary := shutil.which(_EXE)):
        return Path(binary).resolve()
    raise FileNotFoundError(f"{filename} missing, set {env}")


def _loopback(url: str) -> str:
    value = httpx.URL(url)
    if (
        value.scheme not in {"http", "https"}
        or value.host not in {HOST, "localhost", "::1"}
        or value.path.rstrip("/") not in {"", "/v1"}
        or value.userinfo
        or value.query
        or value.fragment
    ):
        raise ValueError("Use a loopback URL with optional /v1 and no embedded credentials")
    return str(value.copy_with(path="/"))


@dataclass
class Session:
    _client: httpx.Client
    info: dict

    def tokenize(self, text: str) -> list[int]:
        response = self._client.post("/tokenize", json={"content": text, "add_special": False})
        response.raise_for_status()
        ids = response.json()["tokens"]
        if not isinstance(ids, list) or any(type(t) is not int for t in ids):
            raise ValueError("Expected integer IDs from /tokenize")
        return ids

    def chat(self, messages: list[dict[str, str]]) -> dict:
        payload = {"model": self.info["model"], "messages": messages, **SAMPLING}
        response = self._client.post("/v1/chat/completions", json=payload)
        response.raise_for_status()
        raw = response.json()
        usage = raw.get("usage") or {}
        if (
            any(
                type(usage.get(k)) is not int or usage[k] < 0
                for k in ("prompt_tokens", "completion_tokens")
            )
            or not usage["prompt_tokens"]
        ):
            raise ValueError("Missing or invalid inference usage")
        if raw.get("model", self.info["model"]) != self.info["model"]:
            raise ValueError("Unexpected model in completion")
        return raw


def _wait(client: httpx.Client, process: subprocess.Popen) -> None:
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"llama-server exited during startup ({process.returncode})")
        try:
            if client.get("/health", timeout=3).is_success:
                return
        except httpx.TransportError:
            pass
        time.sleep(0.25)
    raise TimeoutError("llama-server not ready after 150 s")


def _stop(process: subprocess.Popen) -> str:
    if process.poll() is not None:
        return "already exited"
    event = signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT
    try:
        process.send_signal(event)
        process.wait(timeout=20)
        return event.name
    except (OSError, subprocess.TimeoutExpired):
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=10)
            return "terminate"
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)
            return "kill"


@contextmanager
def _owned(
    binary: Path, path: Path, device: str, info: dict
) -> Iterator[tuple[str, str, subprocess.Popen]]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("LLAMA_", "HF_", "OPENAI_", "GGML_", "LLM_", "CUTWITNESS_"))
    }
    startup = None
    flags = 0
    if os.name == "nt":
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = subprocess.SW_HIDE
        flags = subprocess.CREATE_NEW_PROCESS_GROUP

    def probe(option: str) -> list[str]:
        probe = subprocess.run(
            [str(binary), option],
            env=env,
            startupinfo=startup,
            check=True,
            capture_output=True,
            timeout=30,
        )
        return (probe.stdout + probe.stderr).decode("utf-8", "replace").splitlines()

    version = next((s for s in probe("--version") if s.startswith("version:")), "unknown")
    label = "CPU"
    if device != "none":
        label = next(
            (
                s.strip().split(" (")[0]
                for s in probe("--list-devices")
                if s.strip().startswith(device + ":")
            ),
            "",
        )
        if not label:
            raise ValueError("Device unavailable, use --device none for CPU")
    settings = [
        "--offline",
        "--no-ui",
        "--no-slots",
        "--no-agent",
        "--parallel",
        "1",
        "--ctx-size",
        "8192",
        "--seed",
        "0",
        "--flash-attn",
        "on",
        "--cache-ram",
        "0",
        "--no-cache-prompt",
        "--threads",
        "4",
        "--device",
        device,
        "--gpu-layers",
        "0" if device == "none" else "99",
    ]
    info.update(
        backend="llama.cpp",
        version=version,
        server_sha256=_digest(binary),
        device=label,
        settings=settings,
    )
    with tempfile.TemporaryDirectory(prefix="cutwitness-") as tmp:
        key = secrets.token_urlsafe(32)
        secret = Path(tmp) / "key"
        secret.write_text(key + "\n", encoding="ascii")
        with socket.socket() as sock:
            sock.bind((HOST, 0))
            port = sock.getsockname()[1]
        command = [
            str(binary),
            "-m",
            path.name,
            "--alias",
            info["model"],
            "--host",
            HOST,
            "--port",
            str(port),
            "--api-key-file",
            str(secret),
            *settings,
        ]
        process = subprocess.Popen(
            command,
            cwd=path.parent,
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            env=env,
            startupinfo=startup,
            creationflags=flags,
            start_new_session=os.name != "nt",
        )
        try:
            yield f"http://{HOST}:{port}", key, process
        finally:
            info["shutdown"] = _stop(process)
            info["exit_code"] = process.returncode
            with socket.socket() as sock:
                sock.settimeout(1)
                info["stopped"] = process.poll() is not None and sock.connect_ex((HOST, port)) != 0
            if not info["stopped"]:
                raise RuntimeError("llama-server process or listening socket still active")


@contextmanager
def connect(
    model: str | None = None,
    base_url: str | None = None,
    weights: Path | None = None,
    server: Path | None = None,
    device: str = "Vulkan0",
) -> Iterator[Session]:
    """Hash the pinned GGUF before launch. A borrowed server can only attest its alias."""
    from contextlib import nullcontext

    if model and model.lower().endswith(".gguf") and weights is None:
        weights, model = Path(model), MODEL
    alias = model or MODEL
    if any(c in alias for c in "/\\\r\n"):
        raise ValueError("Use a local alias, not a path or URL, for the model name")
    base_url = base_url or os.environ.get("CUTWITNESS_BASE_URL")
    url = _loopback(base_url) if base_url else None
    path = _locate(weights, "CUTWITNESS_GGUF", f"{MODEL}.gguf")
    digest = _digest(path)
    if digest != WEIGHTS_SHA256:
        raise ValueError("GGUF SHA-256 differs from the pinned Q4_K_M model")
    info = {
        "sha256": digest,
        "bytes": path.stat().st_size,
        "model": alias,
        "owned": url is None,
        "sampling": SAMPLING.copy(),
        "backend": "external (local file digest and endpoint alias only)",
        "version": None,
        "device": None,
        "settings": None,
    }
    started = time.perf_counter()
    if url:
        runtime = nullcontext((url, os.environ.get("CUTWITNESS_API_KEY"), None))
    else:
        runtime = _owned(_locate(server, "CUTWITNESS_SERVER", _EXE), path, device, info)
    with runtime as (endpoint, key, child):
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        with httpx.Client(
            base_url=endpoint, headers=headers, trust_env=False, follow_redirects=False, timeout=300
        ) as client:
            if child is not None:
                _wait(client, child)
            response = client.get("/v1/models", timeout=10)
            response.raise_for_status()
            if alias not in {m["id"] for m in response.json()["data"]}:
                raise ValueError("Requested model absent from /v1/models")
            info["startup_ms"] = (time.perf_counter() - started) * 1000
            yield Session(client, info)
