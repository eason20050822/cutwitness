"""Transport and lifecycle tests. No model or inference endpoint is needed."""

import hashlib
import json
import subprocess
from unittest.mock import Mock

import httpx
import pytest

from cutwitness.eval import server


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org",
        "http://127.0.0.1@invalid.test",
        "http://localhost/a",
        "http://alice:test@localhost",
        "http://localhost:8000?key=x",
        "file:///private",
    ],
)
def test_no_outbound_connections(url):
    with pytest.raises(ValueError):
        server._loopback(url)


def test_base_url_with_openai_suffix():
    assert server._loopback("http://127.0.0.1:8100/v1/") == "http://127.0.0.1:8100/"
    assert server._loopback("http://[::1]:8000") == "http://[::1]:8000/"


def test_wrong_model_is_rejected_before_launch(tmp_path, monkeypatch):
    bad = tmp_path / "weights.gguf"
    bad.write_bytes(b"not a model")
    monkeypatch.delenv("CUTWITNESS_BASE_URL", raising=False)
    monkeypatch.setenv("CUTWITNESS_GGUF", str(bad))
    popen = Mock()
    monkeypatch.setattr(subprocess, "Popen", popen)
    assert server._digest(bad) == hashlib.sha256(bad.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="SHA-256"), server.connect():
        pytest.fail("model digest was ignored")
    popen.assert_not_called()


def test_borrowed_endpoint_checks_model_and_keeps_ownership(tmp_path, monkeypatch):
    weights = tmp_path / "fixture.gguf"
    weights.write_bytes(b"transport fixture")
    monkeypatch.setattr(server, "WEIGHTS_SHA256", server._digest(weights))
    monkeypatch.setenv("CUTWITNESS_API_KEY", "private-sentinel")
    monkeypatch.setenv("CUTWITNESS_BASE_URL", "http://localhost:2222/v1")
    client_class = httpx.Client
    stop = Mock()
    monkeypatch.setattr(server, "_stop", stop)

    def handler(request):
        assert request.headers["authorization"] == "Bearer private-sentinel"
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "fixture"}]})
        assert request.url.path == "/tokenize"
        assert json.loads(request.content) == {"content": "a", "add_special": False}
        return httpx.Response(200, json={"tokens": [64]})

    def factory(**kwargs):
        assert not kwargs["trust_env"] and not kwargs["follow_redirects"]
        return client_class(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(httpx, "Client", factory)
    with server.connect(model="fixture", weights=weights) as session:
        assert session.tokenize("a") == [64]
        assert session.info["owned"] is False
        assert "private-sentinel" not in json.dumps(session.info)
        assert str(tmp_path) not in json.dumps(session.info)
    with pytest.raises(ValueError, match="absent"), server.connect(weights=weights):
        pytest.fail("model alias mismatch was ignored")
    stop.assert_not_called()


def test_shutdown_escalates_only_on_timeout():
    process = Mock()
    process.poll.return_value = None
    process.wait.side_effect = [
        subprocess.TimeoutExpired("owned", 20),
        subprocess.TimeoutExpired("owned", 10),
        0,
    ]
    assert server._stop(process) == "kill"
    process.send_signal.assert_called_once()
    process.terminate.assert_called_once()
    process.kill.assert_called_once()
    process.poll.return_value = 0
    assert server._stop(process) == "already exited"
    process.kill.assert_called_once()
