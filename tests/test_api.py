import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from unitlab.model import APIModel
from unitlab.cli import main


@pytest.mark.parametrize("status,payload", [
    (200, {"choices": [{"message": {"content": '{"tests": []}'}}],
           "usage": {"prompt_tokens": 12, "completion_tokens": 7}}),
    (401, {"error": "secret-for-test"}),
    (200, {"choices": []}),
])
def test_api_contract_and_errors(monkeypatch, status, payload):
    monkeypatch.setenv("UNITLAB_API_KEY", "secret-for-test")
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append((self.path, self.headers["Authorization"],
                             json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        model = APIModel("chosen-model", f"http://127.0.0.1:{server.server_port}/v1/", json_mode=True)
        if status == 200 and payload["choices"]:
            result = model.complete([{"role": "user", "content": "test"}])
            assert result["usage"] == {"input_tokens": 12, "output_tokens": 7}
        else:
            with pytest.raises(ValueError) as error:
                model.complete([])
            assert "secret-for-test" not in str(error.value)
        assert received[0][0] == "/v1/chat/completions"
        assert received[0][1] == "Bearer secret-for-test"
        assert received[0][2]["model"] == "chosen-model"
        assert received[0][2]["response_format"] == {"type": "json_object"}
        assert "seed" not in received[0][2]
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_api_configuration_validation(monkeypatch):
    monkeypatch.delenv("UNITLAB_API_KEY", raising=False)
    with pytest.raises(ValueError, match="密钥环境变量"):
        APIModel("model", "https://example.com/v1")
    with pytest.raises(ValueError, match="填写"):
        APIModel(None, None)
    with pytest.raises(ValueError, match="HTTPS"):
        APIModel("model", "http://example.com/v1")


def test_cli_api_missing_config_does_not_create_output(tmp_path, monkeypatch):
    monkeypatch.delenv("UNITLAB_MODEL", raising=False)
    monkeypatch.delenv("UNITLAB_BASE_URL", raising=False)
    destination = tmp_path / "out"
    assert main(["generate", "examples/subjects.py", "--function", "clamp", "--provider", "api",
                 "--output", str(destination)]) == 2
    assert not destination.exists()
