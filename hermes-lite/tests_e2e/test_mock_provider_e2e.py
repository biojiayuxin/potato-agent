from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from contextlib import AbstractContextManager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

import pytest


LITE_ROOT = Path(__file__).resolve().parents[1]
RUNTIME_PROFILE = LITE_ROOT / "runtime-profile.yaml"
DEFAULT_TEST_PYTHONS = (
    Path("/opt/potato-hermes-lite/current/venv/bin/python3"),
    Path("/opt/hermes-agent-venv/bin/python3"),
)


def _test_python() -> Path:
    configured = os.environ.get("HERMES_LITE_E2E_PYTHON", "").strip()
    if configured:
        python = Path(configured)
        if python.is_file():
            return python
        pytest.fail(f"Hermes Lite E2E Python does not exist: {python}")
    for python in DEFAULT_TEST_PYTHONS:
        if python.is_file():
            return python
    pytest.fail(
        "no Hermes Lite E2E Python found; set HERMES_LITE_E2E_PYTHON to a "
        "Python environment containing the pinned Lite dependencies"
    )


def _site_packages(python: Path) -> Path:
    candidates = sorted((python.parent.parent / "lib").glob("python*/site-packages"))
    if not candidates:
        pytest.fail(f"no site-packages found for {python}")
    return candidates[-1]


def _chat_chunk(
    delta: dict[str, Any], *, finish_reason: str | None = None
) -> dict[str, Any]:
    return {
        "id": "chatcmpl-hermes-lite-e2e",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "mock-model",
        "choices": [
            {
                "index": 0,
                "delta": delta,
                "finish_reason": finish_reason,
            }
        ],
    }


class _MockProviderState:
    def __init__(self, plans: list[dict[str, Any]]) -> None:
        self.plans = plans
        self.plan_selector = None
        self.streaming_request_count = 0
        self.requests: list[dict[str, Any]] = []
        self.request_paths: list[str] = []
        self.request_headers: list[dict[str, str]] = []
        self.condition = threading.Condition()
        self.first_chunk_sent = threading.Event()
        self.release_stream = threading.Event()

    def record(
        self, body: dict[str, Any], headers: dict[str, str], path: str
    ) -> dict[str, Any]:
        with self.condition:
            self.requests.append(body)
            self.request_paths.append(path)
            self.request_headers.append(headers)
            if body.get("stream") is True:
                plan_index = self.streaming_request_count
                self.streaming_request_count += 1
            else:
                plan_index = None
            self.condition.notify_all()
        # Hermes generates titles through a separate non-streaming request.
        # Do not let that asynchronous auxiliary call consume a conversation
        # plan and make the E2E outcome depend on thread scheduling.
        if plan_index is None:
            return {"kind": "text", "text": "Mock session title"}
        if self.plan_selector is not None:
            return self.plan_selector(body)
        if plan_index >= len(self.plans):
            return {"kind": "text", "text": f"Mock reply {plan_index + 1}"}
        return self.plans[plan_index]

    def wait_for_requests(self, count: int, timeout: float = 15.0) -> None:
        deadline = time.monotonic() + timeout
        with self.condition:
            while len(self.requests) < count:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    pytest.fail(
                        f"mock provider received {len(self.requests)} requests, "
                        f"expected at least {count}"
                    )
                self.condition.wait(remaining)


class _DaemonThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True


class MockProvider(AbstractContextManager["MockProvider"]):
    def __init__(self, plans: list[dict[str, Any]]) -> None:
        self.state = _MockProviderState(plans)
        state = self.state

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, _format: str, *_args: Any) -> None:
                return

            def do_GET(self) -> None:
                if self.path.rstrip("/") != "/v1/models":
                    self.send_error(404)
                    return
                self._send_json(
                    {
                        "object": "list",
                        "data": [
                            {
                                "id": "mock-model",
                                "object": "model",
                                "created": 1,
                                "owned_by": "mock",
                            }
                        ],
                    }
                )

            def do_POST(self) -> None:
                request_path = self.path.rstrip("/")
                if request_path not in {"/v1/chat/completions", "/v1/responses"}:
                    self.send_error(404)
                    return
                raw_length = self.headers.get("Content-Length", "0")
                try:
                    length = int(raw_length)
                    body = json.loads(self.rfile.read(length))
                except (ValueError, json.JSONDecodeError):
                    self.send_error(400)
                    return
                if not isinstance(body, dict):
                    self.send_error(400)
                    return
                plan = state.record(
                    body,
                    {key.lower(): value for key, value in self.headers.items()},
                    request_path,
                )
                if request_path == "/v1/responses":
                    if not body.get("stream"):
                        self.send_error(400, "mock Responses endpoint requires stream=true")
                        return
                    self._send_responses_stream(plan)
                elif body.get("stream"):
                    self._send_stream(plan)
                else:
                    self._send_json(
                        {
                            "id": "chatcmpl-hermes-lite-e2e",
                            "object": "chat.completion",
                            "created": 1,
                            "model": "mock-model",
                            "choices": [
                                {
                                    "index": 0,
                                    "message": {
                                        "role": "assistant",
                                        "content": str(plan.get("text") or "Mock reply"),
                                    },
                                    "finish_reason": "stop",
                                }
                            ],
                        }
                    )

            def _send_json(self, value: dict[str, Any]) -> None:
                encoded = json.dumps(value).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)
                self.wfile.flush()

            def _write_sse(self, value: dict[str, Any] | str) -> bool:
                if isinstance(value, str):
                    encoded = f"data: {value}\n\n".encode("utf-8")
                else:
                    encoded = f"data: {json.dumps(value)}\n\n".encode("utf-8")
                try:
                    self.wfile.write(encoded)
                    self.wfile.flush()
                    return True
                except (BrokenPipeError, ConnectionResetError):
                    return False

            def _send_stream(self, plan: dict[str, Any]) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True

                kind = plan.get("kind", "text")
                if kind == "tool":
                    arguments = plan.get("arguments", {"command": plan.get("command", "")})
                    chunks = [
                        _chat_chunk(
                            {
                                "role": "assistant",
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "id": "call-hermes-lite-e2e",
                                        "type": "function",
                                        "function": {
                                            "name": plan.get("name", "terminal"),
                                            "arguments": "",
                                        },
                                    }
                                ],
                            }
                        ),
                        _chat_chunk(
                            {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "function": {
                                            "arguments": json.dumps(
                                                arguments
                                            )
                                        },
                                    }
                                ]
                            }
                        ),
                        _chat_chunk({}, finish_reason="tool_calls"),
                    ]
                else:
                    text = str(plan.get("text") or "Mock reply")
                    midpoint = max(1, len(text) // 2)
                    chunks = [
                        _chat_chunk(
                            {"role": "assistant", "content": text[:midpoint]}
                        )
                    ]
                    if kind == "blocked":
                        if not self._write_sse(chunks[0]):
                            return
                        state.first_chunk_sent.set()
                        state.release_stream.wait(timeout=15.0)
                        chunks = [_chat_chunk({"content": text[midpoint:]})]
                    elif text[midpoint:]:
                        chunks.append(_chat_chunk({"content": text[midpoint:]}))
                    chunks.append(_chat_chunk({}, finish_reason="stop"))

                for chunk in chunks:
                    if not self._write_sse(chunk):
                        return
                self._write_sse(
                    {
                        "id": "chatcmpl-hermes-lite-e2e",
                        "object": "chat.completion.chunk",
                        "created": 1,
                        "model": "mock-model",
                        "choices": [],
                        "usage": {
                            "prompt_tokens": 10,
                            "completion_tokens": 2,
                            "total_tokens": 12,
                        },
                    }
                )
                self._write_sse("[DONE]")

            def _send_responses_stream(self, plan: dict[str, Any]) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True

                response_status = str(plan.get("status") or "completed")
                text = str(plan.get("text") or "Mock Responses reply")
                response_id = "resp-hermes-lite-e2e"
                message_id = "msg-hermes-lite-e2e"
                midpoint = max(1, len(text) // 2)
                message = {
                    "id": message_id,
                    "type": "message",
                    "role": "assistant",
                    "status": "completed",
                    "content": [
                        {
                            "type": "output_text",
                            "text": text,
                            "annotations": [],
                            "logprobs": [],
                        }
                    ],
                }
                events = [
                    {
                        "type": "response.output_text.delta",
                        "sequence_number": 1,
                        "item_id": message_id,
                        "output_index": 0,
                        "content_index": 0,
                        "delta": text[:midpoint],
                        "logprobs": [],
                    },
                    {
                        "type": "response.output_text.delta",
                        "sequence_number": 2,
                        "item_id": message_id,
                        "output_index": 0,
                        "content_index": 0,
                        "delta": text[midpoint:],
                        "logprobs": [],
                    },
                    {
                        "type": "response.output_item.done",
                        "sequence_number": 3,
                        "output_index": 0,
                        "item": message,
                    },
                    {
                        "type": f"response.{response_status}",
                        "sequence_number": 4,
                        "response": {
                            "id": response_id,
                            "object": "response",
                            "created_at": 1,
                            "completed_at": 1,
                            "status": response_status,
                            "error": None,
                            "incomplete_details": None,
                            "instructions": None,
                            "metadata": {},
                            "model": "mock-model",
                            # The runtime reconstructs content from output_item.done;
                            # Codex has returned null here in production.
                            "output": None,
                            "parallel_tool_calls": True,
                            "temperature": None,
                            "tool_choice": "auto",
                            "tools": [],
                            "top_p": None,
                            "usage": {
                                "input_tokens": 10,
                                "input_tokens_details": {"cached_tokens": 0},
                                "output_tokens": 2,
                                "output_tokens_details": {"reasoning_tokens": 0},
                                "total_tokens": 12,
                            },
                        },
                    },
                ]
                if plan.get("kind") == "reasoning":
                    reasoning = str(plan.get("reasoning") or "No additional answer is needed.")
                    events[:3] = [
                        {
                            "type": "response.reasoning_summary_text.delta",
                            "sequence_number": 1,
                            "item_id": "rs-hermes-lite-e2e",
                            "output_index": 0,
                            "summary_index": 0,
                            "delta": reasoning,
                        },
                        {
                            "type": "response.output_item.done",
                            "sequence_number": 2,
                            "output_index": 0,
                            "item": {
                                "id": "rs-hermes-lite-e2e",
                                "type": "reasoning",
                                "summary": [{"type": "summary_text", "text": reasoning}],
                                "encrypted_content": "opaque-reasoning-fixture",
                            },
                        },
                    ]
                elif plan.get("kind") == "tool":
                    events[:3] = [{
                        "type": "response.output_item.done",
                        "sequence_number": 1,
                        "output_index": 0,
                        "item": {
                            "id": "fc-" + plan.get("call_id", "hermes-lite-e2e"),
                            "call_id": plan.get("call_id", "call-hermes-lite-e2e"),
                            "type": "function_call",
                            "status": "completed",
                            "name": plan["name"],
                            "arguments": json.dumps(plan["arguments"]),
                        },
                    }]
                for event in events:
                    if not self._write_sse(event):
                        return
                self._write_sse("[DONE]")

        self.server = _DaemonThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}/v1"

    def __enter__(self) -> "MockProvider":
        self.thread.start()
        return self

    def __exit__(self, *_args: Any) -> None:
        self.state.release_stream.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5.0)


class GatewayProcess(AbstractContextManager["GatewayProcess"]):
    def __init__(
        self,
        root: Path,
        provider: MockProvider,
        *,
        api_mode: str = "chat_completions",
        gateway_timeout: int | None = None,
        proxy_token: str = "mock-key",
    ) -> None:
        self.root = root
        self.home = root / "home"
        self.hermes_home = self.home / ".hermes"
        self.work = root / "work"
        self.tmp = root / "tmp"
        self.state_home = root / "state"
        for path in (
            self.home,
            self.hermes_home,
            self.work,
            self.tmp,
            self.state_home,
        ):
            path.mkdir(parents=True, exist_ok=True)
        (self.hermes_home / "config.yaml").write_text(
            "\n".join(
                [
                    "model:",
                    "  default: mock-model",
                    "  provider: custom",
                    f"  base_url: {provider.base_url}",
                    f"  api_key: {proxy_token}",
                    f"  api_mode: {api_mode}",
                    "agent:",
                    "  max_turns: 4",
                    "  api_max_retries: 1",
                    "  task_completion_guidance: false",
                    "  environment_probe: false",
                    "approvals:",
                    "  mode: manual",
                    *(
                        [f"  gateway_timeout: {gateway_timeout}"]
                        if gateway_timeout is not None
                        else []
                    ),
                    "terminal:",
                    f"  cwd: {self.work}",
                    "  timeout: 5",
                    "",
                ]
            ),
            encoding="utf-8",
        )

        python = _test_python()
        site_packages = _site_packages(python)
        env = {
            "AGENT_BROWSER_ENGINE": "chrome",
            "BROWSER_CDP_URL": "",
            "CAMOFOX_URL": "",
            "HOME": str(self.home),
            "HERMES_BUNDLED_SKILLS": str(LITE_ROOT / "skills"),
            "HERMES_DISABLE_CRON": "1",
            "HERMES_DISABLE_GATEWAY_PLATFORMS": "1",
            "HERMES_DISABLE_KANBAN": "1",
            "HERMES_DISABLE_LAZY_INSTALLS": "1",
            "HERMES_DISABLE_MCP": "1",
            "HERMES_HOME": str(self.hermes_home),
            "HERMES_OPTIONAL_SKILLS": str(LITE_ROOT / "optional-skills"),
            "HERMES_PYTHON_SRC_ROOT": str(LITE_ROOT),
            "HERMES_RUNTIME_PROFILE_PATH": str(RUNTIME_PROFILE),
            "HERMES_SKIP_NODE_BOOTSTRAP": "1",
            "HERMES_TUI_GATEWAY_SHUTDOWN_GRACE_S": "0.2",
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "NO_PROXY": "127.0.0.1,localhost",
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONNOUSERSITE": "1",
            "PYTHONPATH": os.pathsep.join((str(LITE_ROOT), str(site_packages))),
            "PYTHONUNBUFFERED": "1",
            "TERMINAL_CWD": str(self.work),
            "TERMINAL_ENV": "local",
            "TMPDIR": str(self.tmp),
            "XDG_CACHE_HOME": str(root / "cache"),
            "XDG_CONFIG_HOME": str(root / "config"),
            "XDG_STATE_HOME": str(self.state_home),
        }
        self.process = subprocess.Popen(
            [str(python), "-S", "-B", "-m", "tui_gateway.entry"],
            cwd=self.work,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        self.messages: queue.Queue[dict[str, Any]] = queue.Queue()
        self.deferred: list[dict[str, Any]] = []
        self.all_messages: list[dict[str, Any]] = []
        self.stderr: list[str] = []
        self.request_id = 0
        self._reader = threading.Thread(target=self._read_stdout, daemon=True)
        self._stderr_reader = threading.Thread(target=self._read_stderr, daemon=True)
        self._reader.start()
        self._stderr_reader.start()

    def _read_stdout(self) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                self.stderr.append(f"non-JSON stdout: {line.rstrip()}")
                continue
            if isinstance(value, dict):
                self.all_messages.append(value)
                self.messages.put(value)

    def _read_stderr(self) -> None:
        assert self.process.stderr is not None
        for line in self.process.stderr:
            self.stderr.append(line.rstrip())

    def diagnostics(self) -> str:
        protocol = json.dumps(self.all_messages[-30:], ensure_ascii=False, indent=2)
        errors = "\n".join(self.stderr[-80:])
        return f"recent protocol messages:\n{protocol}\nrecent stderr:\n{errors}"

    def wait_for(
        self, predicate: Callable[[dict[str, Any]], bool], timeout: float = 30.0
    ) -> dict[str, Any]:
        for index, message in enumerate(self.deferred):
            if predicate(message):
                return self.deferred.pop(index)
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                pytest.fail(
                    "timed out waiting for gateway message\n" + self.diagnostics()
                )
            try:
                message = self.messages.get(timeout=min(0.25, remaining))
            except queue.Empty:
                if self.process.poll() is not None:
                    pytest.fail(
                        f"gateway exited with {self.process.returncode}\n"
                        + self.diagnostics()
                    )
                continue
            if predicate(message):
                return message
            self.deferred.append(message)

    def wait_event(
        self, event_type: str, *, session_id: str | None = None, timeout: float = 30.0
    ) -> dict[str, Any]:
        def matches(message: dict[str, Any]) -> bool:
            params = message.get("params")
            return (
                message.get("method") == "event"
                and isinstance(params, dict)
                and params.get("type") == event_type
                and (session_id is None or params.get("session_id") == session_id)
            )

        return self.wait_for(matches, timeout=timeout)

    def send(self, method: str, params: dict[str, Any]) -> int:
        self.request_id += 1
        request_id = self.request_id
        assert self.process.stdin is not None
        self.process.stdin.write(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "method": method,
                    "params": params,
                }
            )
            + "\n"
        )
        self.process.stdin.flush()
        return request_id

    def response(self, request_id: int, timeout: float = 30.0) -> dict[str, Any]:
        return self.wait_for(
            lambda message: message.get("id") == request_id, timeout=timeout
        )

    def rpc(
        self, method: str, params: dict[str, Any], timeout: float = 30.0
    ) -> dict[str, Any]:
        response = self.response(self.send(method, params), timeout=timeout)
        assert "error" not in response, response
        return response["result"]

    def __enter__(self) -> "GatewayProcess":
        ready = self.wait_event("gateway.ready", timeout=15.0)
        assert ready["params"]["payload"]["skin"]
        return self

    def __exit__(self, *_args: Any) -> None:
        if self.process.stdin is not None and not self.process.stdin.closed:
            self.process.stdin.close()
        try:
            self.process.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            try:
                self.process.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=2.0)
        self._reader.join(timeout=1.0)
        self._stderr_reader.join(timeout=1.0)


def _payload(event: dict[str, Any]) -> dict[str, Any]:
    payload = event["params"].get("payload")
    assert isinstance(payload, dict)
    return payload


def _create_session(gateway: GatewayProcess) -> dict[str, Any]:
    result = gateway.rpc(
        "session.create", {"cols": 100, "cwd": str(gateway.work)}
    )
    assert result["session_id"]
    assert result["stored_session_id"]
    return result


def _image_urls(value):
    if isinstance(value, dict):
        if value.get("type") in {"image_url", "input_image"}:
            source = value.get("image_url")
            return [source.get("url") if isinstance(source, dict) else source]
        return [url for child in value.values() for url in _image_urls(child)]
    if isinstance(value, list):
        return [url for child in value for url in _image_urls(child)]
    return []


@pytest.mark.parametrize("api_mode", ["chat_completions", "codex_responses"])
def test_native_upload_and_read_image_reach_main_model_and_reload_after_resume(tmp_path, api_mode):
    import base64
    from PIL import Image

    path = tmp_path / "page.png"
    Image.new("RGB", (64, 48), (5, 120, 230)).save(path)
    expected = "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()
    config = {"id": "vision", "model": "mock-model", "provider": "custom", "api_mode": api_mode,
              "context_length": 128000, "reasoning_effort": "low", "supports_vision": True}
    if api_mode == "chat_completions":
        config.pop("supports_vision")  # Existing snapshots follow the default multimodal policy.
    plans = [{"kind": "tool", "name": "read_image", "arguments": {"image_url": str(path)}},
             {"kind": "text", "text": "Pixels inspected"}] * 2
    with MockProvider(plans) as provider:
        with GatewayProcess(tmp_path / "gateway", provider, api_mode=api_mode) as gateway:
            created = gateway.rpc("session.create", {"cwd": str(gateway.work), "model_config": config})
            sid = created["session_id"]
            gateway.rpc("prompt.submit", {"session_id": sid, "text": "Inspect this image",
                                          "attachments": [{"path": str(path), "content_type": "image/png"}]})
            completed = _payload(gateway.wait_event("message.complete", session_id=sid))
            assert completed["status"] == "complete", gateway.diagnostics()
            assert completed["text"] == "Pixels inspected"
            calls = [r for r in provider.state.requests if r.get("stream")]
            assert len(calls) == 2
            assert _image_urls(calls[0]) == [expected]
            assert _image_urls(calls[1]).count(expected) == 2
            names = {tool.get("name") or tool.get("function", {}).get("name") for tool in calls[0]["tools"]}
            assert "read_image" in names and "vision_analyze" not in names
            if api_mode == "chat_completions":
                tool_index = next(i for i, m in enumerate(calls[1]["messages"]) if m.get("role") == "tool")
                assert isinstance(calls[1]["messages"][tool_index]["content"], str)
                assert calls[1]["messages"][tool_index + 1]["role"] == "user"
            else:
                output = next(m for m in calls[1]["input"] if m.get("type") == "function_call_output")
                assert expected in _image_urls(output["output"])
        with GatewayProcess(tmp_path / "gateway", provider, api_mode=api_mode) as gateway:
            resumed = gateway.rpc("session.resume", {"session_id": created["stored_session_id"], "model_config": config})
            assert "base64," not in json.dumps(resumed)
            sid = resumed["session_id"]
            gateway.rpc("prompt.submit", {"session_id": sid, "text": "Reload the source image and inspect it again"})
            completed = _payload(gateway.wait_event("message.complete", session_id=sid))
            assert completed["status"] == "complete", gateway.diagnostics()
            calls = [r for r in provider.state.requests if r.get("stream")]
            assert len(calls) == 4
            assert _image_urls(calls[2]) == []
            assert _image_urls(calls[3]) == [expected]
        assert not any(_image_urls(r) for r in provider.state.requests if not r.get("stream"))


@pytest.mark.parametrize("api_mode", ["chat_completions", "codex_responses"])
def test_phone_photos_reach_main_model_as_primary_images(tmp_path, api_mode):
    import base64
    import io

    from PIL import Image
    from pillow_heif import from_pillow

    hdr = tmp_path / "hdr.jpg"
    Image.new("RGB", (96, 64), "red").save(
        hdr, "MPO", save_all=True, append_images=[Image.new("RGB", (32, 32), "black")]
    )
    heic = tmp_path / "photo.HEIC"
    from_pillow(Image.new("RGB", (64, 96), "blue")).save(heic)
    config = {"id": "vision", "model": "mock-model", "provider": "custom", "api_mode": api_mode,
              "context_length": 128000, "reasoning_effort": "low", "supports_vision": True}
    plans = [{"kind": "tool", "name": "read_image", "arguments": {"image_url": str(heic)}},
             {"kind": "text", "text": "Compared photos"}]
    with MockProvider(plans) as provider:
        with GatewayProcess(tmp_path / "gateway", provider, api_mode=api_mode) as gateway:
            sid = gateway.rpc("session.create", {"cwd": str(gateway.work), "model_config": config})["session_id"]
            gateway.rpc("prompt.submit", {
                "session_id": sid, "text": "Compare the photos",
                "attachments": [{"path": str(hdr), "content_type": "image/jpeg"},
                                {"path": str(heic), "content_type": "application/octet-stream"}],
            })
            completed = _payload(gateway.wait_event("message.complete", session_id=sid))
            assert completed["status"] == "complete", gateway.diagnostics()
            calls = [r for r in provider.state.requests if r.get("stream")]
            assert len(calls) == 2
            urls = _image_urls(calls[0])
            assert len(urls) == 2
            for url, size, channel in zip(urls, [(96, 64), (64, 96)], [0, 2], strict=True):
                assert url.startswith("data:image/jpeg;base64,")
                with Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))) as img:
                    assert img.format == "JPEG" and img.size == size
                    assert img.getpixel((10, 10))[channel] > 230
            assert _image_urls(calls[1]) == [*urls, urls[1]]


def test_pdf_selected_page_render_then_native_read_image(tmp_path):
    import base64
    import io
    import shlex
    import shutil
    from PIL import Image

    if not shutil.which("pdftocairo"):
        pytest.skip("pdftocairo is required for PDF rendering")
    pdf = tmp_path / "two-pages.pdf"
    Image.new("RGB", (64, 48), "red").save(pdf, save_all=True, append_images=[Image.new("RGB", (64, 48), "blue")])
    png = tmp_path / "second-page.png"
    command = "pdftocairo -f 2 -l 2 -singlefile -png -r 180 " + shlex.quote(str(pdf)) + " " + shlex.quote(str(png.with_suffix("")))
    plans = [{"kind": "tool", "name": "terminal", "arguments": {"command": command}},
             {"kind": "tool", "name": "read_image", "arguments": {"image_url": str(png)}},
             {"kind": "text", "text": "Second page inspected"}]
    config = {"id": "vision", "model": "mock-model", "provider": "custom", "api_mode": "chat_completions",
              "context_length": 128000, "reasoning_effort": "low", "supports_vision": True}
    with MockProvider(plans) as provider, GatewayProcess(tmp_path / "gateway", provider) as gateway:
        sid = gateway.rpc("session.create", {"cwd": str(gateway.work), "model_config": config})["session_id"]
        gateway.rpc("prompt.submit", {"session_id": sid, "text": f"Render physical page 2 of {pdf} and inspect it"})
        completed = _payload(gateway.wait_event("message.complete", session_id=sid))
        assert completed["status"] == "complete", gateway.diagnostics()
        calls = [r for r in provider.state.requests if r.get("stream")]
        assert len(calls) == 3
        data = base64.b64decode(_image_urls(calls[-1])[0].split(",", 1)[1])
        assert data == png.read_bytes()
        with Image.open(io.BytesIO(data)) as img:
            red, green, blue = img.convert("RGB").getpixel((img.width // 2, img.height // 2))
            assert blue > 200 and red < 30 and green < 30


def test_patch_retry_preserves_model_reply(tmp_path: Path) -> None:
    root = tmp_path / "gateway"
    target = root / "work" / "example.txt"
    reply = "Updated example.txt."
    plans = [
        {
            "kind": "tool",
            "name": "patch",
            "arguments": {"path": path, "old_string": "before", "new_string": "after"},
        }
        for path in ("work/example.txt", str(target))
    ]
    plans.append({"kind": "text", "text": reply})

    with MockProvider(plans) as provider, GatewayProcess(root, provider) as gateway:
        target.write_text("before\n", encoding="utf-8")
        sid = _create_session(gateway)["session_id"]
        gateway.rpc("prompt.submit", {"session_id": sid, "text": "Update example.txt."})
        completed = _payload(gateway.wait_event("message.complete", session_id=sid))

        requests = [r for r in provider.state.requests if r.get("stream")]
        _, retry, final = requests
        failure = json.loads(retry["messages"][-1]["content"])
        assert failure["success"] is False
        assert "Failed to read file" in failure["error"]
        assert json.loads(final["messages"][-1]["content"])["success"] is True
        assert target.read_text(encoding="utf-8") == "after\n"
        assert completed["status"] == "complete"
        assert completed["text"] == reply


def test_prompt_submit_and_resume_use_only_lite_runtime(tmp_path: Path) -> None:
    with MockProvider(
        [
            {"kind": "text", "text": "Mock reply one"},
            {"kind": "text", "text": "Mock reply two"},
        ]
    ) as provider:
        with GatewayProcess(tmp_path / "gateway", provider) as gateway:
            created = _create_session(gateway)
            sid = created["session_id"]

            submit = gateway.rpc(
                "prompt.submit", {"session_id": sid, "text": "first prompt", "turn_id": "first-turn"}
            )
            assert submit == {"status": "streaming"}
            complete = _payload(
                gateway.wait_event("message.complete", session_id=sid)
            )
            assert complete["status"] == "complete"
            assert complete["text"] == "Mock reply one"
            assert complete["turn_id"] == "first-turn"
            recovered = gateway.rpc("session.turn_state", {
                "session_id": sid, "turn_id": "first-turn",
            })
            assert recovered["outcome"]["payload"] == complete
            assert complete["_fork_raw_boundary"]["physical_session_id"] == created[
                "stored_session_id"
            ]
            assert complete["_fork_raw_boundary"]["active_message_head"] > 0

            provider.state.wait_for_requests(1)
            first_request = provider.state.requests[0]
            assert first_request["model"] == "mock-model"
            assert first_request["stream"] is True
            assert any(
                message.get("role") == "user"
                and message.get("content") == "first prompt"
                for message in first_request["messages"]
            )
            expected_tools = (LITE_ROOT / "manifests" / "model-tools.txt").read_text(
                encoding="utf-8"
            ).splitlines()
            actual_tools = [
                item["function"]["name"] for item in first_request.get("tools", [])
            ]
            assert set(actual_tools) <= set(expected_tools)
            assert {"terminal", "read_file", "write_file", "patch"} <= set(
                actual_tools
            )
            assert (
                provider.state.request_headers[0].get("authorization")
                == "Bearer mock-key"
            )

            resumed = gateway.rpc(
                "session.resume",
                {"session_id": created["stored_session_id"], "cols": 100},
            )
            deadline = time.monotonic() + 2.0
            while resumed.get("running") and time.monotonic() < deadline:
                time.sleep(0.01)
                resumed = gateway.rpc(
                    "session.resume",
                    {"session_id": created["stored_session_id"], "cols": 100},
                )
            assert resumed.get("running") is False
            resumed_sid = resumed["session_id"]
            serialized_messages = json.dumps(resumed["messages"], ensure_ascii=False)
            assert "first prompt" in serialized_messages
            assert "Mock reply one" in serialized_messages

            second_submit = gateway.rpc(
                "prompt.submit",
                {"session_id": resumed_sid, "text": "second prompt"},
            )
            assert second_submit == {"status": "streaming"}
            second_complete = _payload(
                gateway.wait_event("message.complete", session_id=resumed_sid)
            )
            assert second_complete["status"] == "complete"
            assert second_complete["text"] == "Mock reply two"
            assert second_complete["_fork_raw_boundary"]["physical_session_id"] == created[
                "stored_session_id"
            ]
            assert (
                second_complete["_fork_raw_boundary"]["active_message_head"]
                > complete["_fork_raw_boundary"]["active_message_head"]
            )
            provider.state.wait_for_requests(2)

            state_db = gateway.hermes_home / "state.db"
            assert state_db.is_file()
            assert state_db.is_relative_to(tmp_path)


def test_codex_responses_prompt_submit_streams_to_completion(
    tmp_path: Path,
) -> None:
    with MockProvider(
        [{"kind": "text", "text": "Mock Codex Responses reply"}]
    ) as provider:
        with GatewayProcess(
            tmp_path / "gateway", provider, api_mode="codex_responses"
        ) as gateway:
            sid = _create_session(gateway)["session_id"]
            submit = gateway.rpc(
                "prompt.submit",
                {"session_id": sid, "text": "codex responses prompt"},
            )
            assert submit == {"status": "streaming"}

            complete = _payload(
                gateway.wait_event("message.complete", session_id=sid)
            )
            assert complete["status"] == "complete"
            assert complete["text"] == "Mock Codex Responses reply"

            provider.state.wait_for_requests(1)
            request = provider.state.requests[0]
            assert provider.state.request_paths[0] == "/v1/responses"
            assert request["model"] == "mock-model"
            assert request["stream"] is True
            assert request["store"] is False
            assert request["tool_choice"] == "auto"
            assert request["parallel_tool_calls"] is True
            assert request["reasoning"] == {
                "effort": "medium",
                "summary": "auto",
            }
            assert request["include"] == ["reasoning.encrypted_content"]
            assert "messages" not in request
            assert "codex responses prompt" in json.dumps(
                request["input"], ensure_ascii=False
            )

            expected_tools = (LITE_ROOT / "manifests" / "model-tools.txt").read_text(
                encoding="utf-8"
            ).splitlines()
            actual_tools = [item["name"] for item in request.get("tools", [])]
            assert set(actual_tools) <= set(expected_tools)
            assert {"terminal", "read_file", "write_file", "patch"} <= set(
                actual_tools
            )
            assert (
                provider.state.request_headers[0].get("authorization")
                == "Bearer mock-key"
            )


@pytest.mark.parametrize("prior_answer", [False, True])
def test_codex_completed_reasoning_only_finishes_without_retry(tmp_path: Path, prior_answer: bool) -> None:
    plans = ([{"kind": "text", "text": "The original question is answered."}] if prior_answer else [])
    plans.append({"kind": "reasoning", "status": "completed"})
    with MockProvider(plans) as provider:
        with GatewayProcess(tmp_path / "gateway", provider, api_mode="codex_responses") as gateway:
            sid = _create_session(gateway)["session_id"]
            # Keep automatic title generation from consuming a response plan.
            gateway.rpc("session.title", {"session_id": sid, "title": "Completion regression"})
            if prior_answer:
                gateway.rpc("prompt.submit", {"session_id": sid, "text": "original question", "turn_id": "first"})
                first = _payload(gateway.wait_event("message.complete", session_id=sid))
                assert first["text"] == "The original question is answered."
                _wait_turn_idle(gateway, sid, "first")

            gateway.rpc("prompt.submit", {"session_id": sid, "text": "review the available information", "turn_id": "reasoning"})
            complete = _payload(gateway.wait_event("message.complete", session_id=sid))
            _wait_turn_idle(gateway, sid, "reasoning")

            assert complete["status"] == "complete", gateway.diagnostics()
            assert complete["text"] == ""
            assert complete["reasoning"] == "No additional answer is needed."
            assert provider.state.streaming_request_count == len(plans)


@pytest.mark.parametrize("exhausted", [False, True])
def test_codex_incomplete_reasoning_only_still_continues_or_reports_error(tmp_path: Path, exhausted: bool) -> None:
    incomplete = {"kind": "reasoning", "status": "incomplete"}
    plans = [incomplete] * 3 if exhausted else [incomplete, {"kind": "reasoning", "status": "completed"}]
    with MockProvider(plans) as provider:
        with GatewayProcess(tmp_path / "gateway", provider, api_mode="codex_responses") as gateway:
            sid = _create_session(gateway)["session_id"]
            gateway.rpc("prompt.submit", {"session_id": sid, "text": "review the available information", "turn_id": "incomplete"})
            complete = _payload(gateway.wait_event("message.complete", session_id=sid))
            _wait_turn_idle(gateway, sid, "incomplete")

            assert provider.state.streaming_request_count == len(plans)
            if exhausted:
                assert complete["status"] == "error"
                assert "remained incomplete" in complete["text"]
            else:
                assert complete["status"] == "complete", gateway.diagnostics()
                assert complete["text"] == ""


def test_session_interrupt_stops_a_streaming_turn(tmp_path: Path) -> None:
    with MockProvider(
        [{"kind": "blocked", "text": "Partial response must stop"}]
    ) as provider:
        with GatewayProcess(tmp_path / "gateway", provider) as gateway:
            sid = _create_session(gateway)["session_id"]
            assert gateway.rpc(
                "prompt.submit", {"session_id": sid, "text": "interrupt me"}
            ) == {"status": "streaming"}

            gateway.wait_event("message.delta", session_id=sid)
            assert provider.state.first_chunk_sent.wait(timeout=5.0)
            interrupt_id = gateway.send("session.interrupt", {"session_id": sid})
            interrupt = gateway.response(interrupt_id, timeout=10.0)
            assert interrupt["result"] == {"status": "interrupted"}
            provider.state.release_stream.set()

            complete = _payload(
                gateway.wait_event("message.complete", session_id=sid, timeout=20.0)
            )
            assert complete["status"] == "interrupted"


def test_sessions_keep_distinct_models_during_streaming_and_cold_resume(tmp_path: Path) -> None:
    fast = {
        "id": "fast", "model": "Fast", "provider": "custom",
        "api_mode": "chat_completions", "context_length": 128_000,
        "reasoning_effort": "low",
    }
    pro = {
        "id": "pro", "model": "Pro", "provider": "custom",
        "api_mode": "codex_responses", "context_length": 256_000,
        "reasoning_effort": "high",
    }
    root = tmp_path / "gateway"
    with MockProvider([]) as provider:
        provider.state.plan_selector = lambda body: (
            {"kind": "blocked", "text": "Fast response remains active"}
            if body["model"] == "Fast" else {"kind": "text", "text": "Pro response"}
        )
        with GatewayProcess(root, provider) as gateway:
            first = gateway.rpc("session.create", {"model_config": fast})
            second = gateway.rpc("session.create", {"model_config": fast})
            sid_a, sid_b = first["session_id"], second["session_id"]
            gateway.rpc("prompt.submit", {"session_id": sid_a, "text": "keep streaming"})
            gateway.wait_event("message.delta", session_id=sid_a)
            assert provider.state.first_chunk_sent.wait(timeout=5.0)

            denied = gateway.response(gateway.send("session.model.set", {
                "session_id": sid_a, "model_config": pro,
            }))
            assert denied["error"]["code"] == 4009
            selected = gateway.rpc("session.model.set", {
                "session_id": second["stored_session_id"], "model_config": pro,
            })
            assert selected == {"found": True, "model_config": pro}
            gateway.rpc("prompt.submit", {"session_id": sid_b, "text": "respond separately"})
            completed = _payload(gateway.wait_event("message.complete", session_id=sid_b))
            assert completed["status"] == "complete"
            assert completed["text"] == "Pro response"

            first_state = gateway.rpc("session.resume", {"session_id": first["stored_session_id"]})
            assert first_state["running"] is True
            assert first_state["info"]["model"] == "Fast"
            assert first_state["info"]["reasoning_effort"] == "low"
            assert first_state["info"]["usage"]["context_max"] == 128_000
            second_state = gateway.rpc("session.resume", {"session_id": second["stored_session_id"]})
            assert second_state["info"]["model"] == "Pro"
            assert second_state["info"]["reasoning_effort"] == "high"
            assert second_state["info"]["usage"]["context_max"] == 256_000
            requests = [
                (body, path, headers)
                for body, path, headers in zip(provider.state.requests, provider.state.request_paths, provider.state.request_headers)
                if body.get("stream") is True
            ]
            assert requests[0][0]["model"] == "Fast"
            assert requests[0][1] == "/v1/chat/completions"
            assert requests[1][0]["model"] == "Pro"
            assert requests[1][1] == "/v1/responses"
            assert requests[1][0]["reasoning"]["effort"] == "high"
            assert all(headers["authorization"] == "Bearer mock-key" for _, _, headers in requests)
            provider.state.release_stream.set()
            assert _payload(gateway.wait_event("message.complete", session_id=sid_a))["status"] == "complete"

        with GatewayProcess(root, provider) as restarted:
            resumed = restarted.rpc("session.resume", {
                "session_id": second["stored_session_id"], "model_config": pro,
            })
            assert resumed["info"]["model"] == "Pro"
            assert resumed["info"]["reasoning_effort"] == "high"
            assert resumed["info"]["usage"]["context_max"] == 256_000
            restarted.rpc("prompt.submit", {"session_id": resumed["session_id"], "text": "after restart"})
            complete = _payload(restarted.wait_event("message.complete", session_id=resumed["session_id"]))
            assert complete["status"] == "complete"
            assert complete["text"] == "Pro response"
            after_restart = [body for body in provider.state.requests if body.get("stream") is True][-1]
            assert after_restart["model"] == "Pro"
            assert after_restart["reasoning"]["effort"] == "high"


def test_catalog_snapshot_proxy_identity_and_hot_upgrade(tmp_path: Path) -> None:
    import socket
    import sqlite3
    from types import SimpleNamespace
    from urllib.request import build_opener, ProxyHandler
    import yaml
    from interface.model_catalog import public_catalog
    from interface.test_model_proxy import _write_configs

    mapping_path, proxy_path = _write_configs(tmp_path)
    mapping = yaml.safe_load(mapping_path.read_text())
    proxy_token = mapping["users"][0]["model_proxy_token"]
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with MockProvider([]) as provider:
        catalog = {
            "schema_version": 2, "catalog_signing_key": "e2e-signing-" + "s" * 64,
            "primary_option_id": "deep", "default_option_id": "fast",
            "backends": {"main": {"model": "gpt-old", "api_mode": "codex_responses",
                                   "base_url": provider.base_url, "api_key": "upstream-private-e2e"}},
            "options": {
                "deep": {"display_name": "Deep", "backend": "main", "reasoning_effort": "xhigh", "context_length": 128000},
                "fast": {"display_name": "Fast", "backend": "main", "reasoning_effort": "medium", "context_length": 128000},
            },
        }
        def publish():
            temporary = proxy_path.with_suffix(".tmp")
            temporary.write_text(yaml.safe_dump(catalog))
            temporary.chmod(0o600)
            temporary.replace(proxy_path)
        def selection():
            entry = public_catalog(catalog)["options"][0]
            return {"id": entry["id"], "model": entry["route"], "upstream_model": entry["model"],
                    **{k: entry[k] for k in ("provider", "api_mode", "reasoning_effort", "context_length", "display_name", "config_revision")}}
        publish()
        old = selection()
        environment = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(LITE_ROOT.parent),
                       "PYTHONDONTWRITEBYTECODE": "1", "POTATO_AGENT_MAPPING_PATH": str(mapping_path),
                       "POTATO_MODEL_PROXY_CONFIG_PATH": str(proxy_path),
                       "POTATO_MODEL_PROXY_USAGE_DB": str(tmp_path / "usage.db"),
                       "NO_PROXY": "127.0.0.1,localhost"}
        log = (tmp_path / "proxy.log").open("w")
        proxy = subprocess.Popen([sys.executable, "-m", "uvicorn", "interface.model_proxy:app",
                                  "--host", "127.0.0.1", "--port", str(port)],
                                 env=environment, cwd=LITE_ROOT.parent, stdout=log, stderr=log)
        try:
            opener = build_opener(ProxyHandler({}))
            deadline = time.monotonic() + 15
            while True:
                try:
                    with opener.open(f"http://127.0.0.1:{port}/openapi.json", timeout=1):
                        break
                except Exception:
                    assert proxy.poll() is None, (tmp_path / "proxy.log").read_text()
                    assert time.monotonic() < deadline, "mock proxy did not start"
                    time.sleep(0.05)
            provider.state.plan_selector = lambda body: (
                {"kind": "blocked", "text": "old snapshot reply"} if body["model"] == "gpt-old"
                else {"kind": "text", "text": "new snapshot reply"})
            endpoint = SimpleNamespace(base_url=f"http://127.0.0.1:{port}/v1")
            gateway_root = tmp_path / "catalog-gateway"
            with GatewayProcess(gateway_root, endpoint, proxy_token=proxy_token) as gateway:
                first = gateway.rpc("session.create", {"model_config": old})
                sid_a = first["session_id"]
                gateway.rpc("prompt.submit", {"session_id": sid_a, "text": "identify model"})
                gateway.wait_event("message.delta", session_id=sid_a)
                catalog["backends"]["main"]["model"] = "gpt-new"
                catalog["options"]["deep"].update(display_name="Research", reasoning_effort="high")
                publish()
                new = selection()
                second = gateway.rpc("session.create", {"model_config": new})
                sid_b = second["session_id"]
                gateway.rpc("prompt.submit", {"session_id": sid_b, "text": "new config"})
                assert _payload(gateway.wait_event("message.complete", session_id=sid_b))["text"] == "new snapshot reply"
                provider.state.release_stream.set()
                assert _payload(gateway.wait_event("message.complete", session_id=sid_a))["text"] == "old snapshot reply"
                gateway.rpc("prompt.submit", {"session_id": sid_a, "text": "still frozen", "model_config": old})
                assert _payload(gateway.wait_event("message.complete", session_id=sid_a))["status"] == "complete"
            with GatewayProcess(gateway_root, endpoint, proxy_token=proxy_token) as restarted:
                resumed = restarted.rpc("session.resume", {"session_id": first["stored_session_id"], "model_config": new})
                assert resumed["info"]["model"] == "gpt-new"
                restarted.rpc("prompt.submit", {"session_id": resumed["session_id"], "text": "after restart"})
                assert _payload(restarted.wait_event("message.complete", session_id=resumed["session_id"]))["status"] == "complete"
            requests = [item for item in provider.state.requests
                        if item.get("stream") and "Conversation started:" in json.dumps(item)]
            assert [item["model"] for item in requests] == ["gpt-old", "gpt-new", "gpt-old", "gpt-new"]
            assert [item["reasoning"]["effort"] for item in requests] == ["xhigh", "high", "xhigh", "high"]
            for item in requests:
                prompt = str(item.get("instructions", "")) + json.dumps(item.get("input", []))
                assert "Model: " + item["model"] in prompt
                assert ".pmc1." not in prompt
                assert "upstream-private-e2e" not in prompt and "e2e-signing-" not in prompt
                assert provider.base_url not in prompt
            with sqlite3.connect(gateway_root / "home/.hermes/state.db") as db:
                assert db.execute("SELECT model FROM sessions WHERE id = ?", (first["stored_session_id"],)).fetchone()[0] == "gpt-new"
                snapshots = [json.loads(row[0]) for row in db.execute("SELECT model_snapshot FROM potato_model_runs")]
                assert {item["upstream_model"] for item in snapshots} == {"gpt-old", "gpt-new"}
        finally:
            proxy.terminate()
            try:
                proxy.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proxy.kill()
                proxy.wait(timeout=5)
            log.close()


def test_approval_deny_prevents_dangerous_terminal_command(tmp_path: Path) -> None:
    protected = tmp_path / "must-survive"
    protected.mkdir()
    marker = protected / "marker.txt"
    marker.write_text("preserve me", encoding="utf-8")
    command = f"rm -rf {protected}"

    with MockProvider(
        [
            {"kind": "tool", "command": command},
            {"kind": "text", "text": "The command was denied."},
        ]
    ) as provider:
        with GatewayProcess(tmp_path / "gateway", provider) as gateway:
            sid = _create_session(gateway)["session_id"]
            assert gateway.rpc(
                "prompt.submit",
                {"session_id": sid, "text": "try the protected command", "turn_id": "approval-turn"},
            ) == {"status": "streaming"}

            approval = _payload(
                gateway.wait_event("approval.request", session_id=sid, timeout=20.0)
            )
            assert approval["command"] == command
            assert approval["approval_id"]
            waiting = gateway.rpc("session.turn_state", {
                "session_id": sid, "turn_id": "approval-turn",
            })
            assert waiting["state"] == "running"
            assert waiting["outcome"] is None
            assert marker.read_text(encoding="utf-8") == "preserve me"
            stale = gateway.rpc(
                "approval.respond",
                {
                    "session_id": sid,
                    "choice": "deny",
                    "approval_id": "not-the-pending-approval",
                },
                timeout=10.0,
            )
            assert stale["resolved"] == 0
            assert marker.read_text(encoding="utf-8") == "preserve me"
            result = gateway.rpc(
                "approval.respond",
                {
                    "session_id": sid,
                    "choice": "deny",
                    "approval_id": approval["approval_id"],
                },
                timeout=10.0,
            )
            assert result["resolved"] == 1

            complete = _payload(
                gateway.wait_event("message.complete", session_id=sid, timeout=20.0)
            )
            assert complete["status"] == "complete"
            assert complete["text"] == "The command was denied."
            assert marker.read_text(encoding="utf-8") == "preserve me"
            provider.state.wait_for_requests(2)
            follow_up = json.dumps(
                provider.state.requests[1]["messages"], ensure_ascii=False
            )
            assert "BLOCKED" in follow_up


def test_approval_timeout_emits_expiration_and_rejects_late_response(
    tmp_path: Path,
) -> None:
    protected = tmp_path / "timeout-must-survive"
    protected.mkdir()
    marker = protected / "marker.txt"
    marker.write_text("preserve me", encoding="utf-8")
    command = f"rm -rf {protected}"

    with MockProvider(
        [
            {"kind": "tool", "command": command},
            {"kind": "text", "text": "The approval expired."},
        ]
    ) as provider:
        with GatewayProcess(
            tmp_path / "gateway",
            provider,
            gateway_timeout=1,
        ) as gateway:
            sid = _create_session(gateway)["session_id"]
            assert gateway.rpc(
                "prompt.submit",
                {"session_id": sid, "text": "try the protected command"},
            ) == {"status": "streaming"}

            approval = _payload(
                gateway.wait_event("approval.request", session_id=sid, timeout=20.0)
            )
            expired = _payload(
                gateway.wait_event("approval.expired", session_id=sid, timeout=10.0)
            )
            assert expired["approval_id"] == approval["approval_id"]
            assert expired["outcome"] == "timeout"
            assert marker.read_text(encoding="utf-8") == "preserve me"

            late = gateway.rpc(
                "approval.respond",
                {
                    "session_id": sid,
                    "choice": "once",
                    "approval_id": approval["approval_id"],
                },
                timeout=10.0,
            )
            assert late["resolved"] == 0

            complete = _payload(
                gateway.wait_event("message.complete", session_id=sid, timeout=20.0)
            )
            assert complete["status"] == "complete"
            assert complete["text"] == "The approval expired."
            assert marker.read_text(encoding="utf-8") == "preserve me"


def _wait_turn_idle(gateway, sid, turn_id):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if gateway.rpc("session.turn_state", {"session_id": sid, "turn_id": turn_id}).get("state") == "finished":
            return
        time.sleep(0.01)
    pytest.fail("turn did not finish cleanup: " + gateway.diagnostics())


def test_background_delegation_continues_across_parent_turns_and_delivers_once(tmp_path: Path) -> None:
    def plan(body):
        messages = body["messages"]
        last_user = next(m["content"] for m in reversed(messages) if m["role"] == "user")
        if last_user == "child-research":
            if messages[-1]["role"] != "tool":
                return {"kind": "tool", "command": "printf child-tool-evidence"}
            assert "child-tool-evidence" in messages[-1]["content"]
            return {"kind": "blocked", "text": "Retained child finding: module A is safe."}
        if "Subagent results" in str(last_user):
            assert "Retained child finding" in str(last_user)
            return {"kind": "text", "text": "Integrated the saved child finding."}
        if last_user == "follow-up":
            return {"kind": "text", "text": "Handled another user request while the child runs."}
        if messages[-1]["role"] == "tool":
            outcome = json.loads(messages[-1]["content"])
            assert outcome.get("status") == "dispatched", outcome
            return {"kind": "text", "text": "Independent parent work finished."}
        return {"kind": "tool", "name": "delegate_task", "arguments": {"goal": "child-research"}}

    with MockProvider([]) as provider:
        provider.state.plan_selector = plan
        with GatewayProcess(tmp_path / "gateway", provider) as gateway:
            created = _create_session(gateway)
            sid = created["session_id"]
            gateway.rpc("prompt.submit", {"session_id": sid, "text": "dispatch", "turn_id": "parent", "delegation_delivery": True})
            done = _payload(gateway.wait_event("message.complete", session_id=sid))
            assert done["text"] == "Independent parent work finished.", gateway.diagnostics()
            # HTTP clients must learn about background work before the first
            # parent completion; waiting for the periodic gateway poll races it.
            assert any(
                item.get("params", {}).get("type") == "delegation.state"
                and item["params"].get("session_id") == sid
                and _payload(item).get("active", 0) > 0
                for item in gateway.all_messages
            ), gateway.diagnostics()
            assert provider.state.first_chunk_sent.wait(5), gateway.diagnostics()
            assert not provider.state.release_stream.is_set()
            _wait_turn_idle(gateway, sid, "parent")
            gateway.rpc("prompt.submit", {"session_id": sid, "text": "follow-up", "turn_id": "followup"})
            assert "another user request" in _payload(gateway.wait_event("message.complete", session_id=sid))["text"]
            provider.state.release_stream.set()
            ready = _payload(gateway.wait_event("delegation.ready", session_id=sid))
            ids = ready["delegation_ids"]
            other = _create_session(gateway)["session_id"]
            assert gateway.rpc("prompt.submit", {"session_id": other, "delegation_ids": ids}) == {"status": "no_results"}
            gateway.rpc("prompt.submit", {"session_id": sid, "delegation_ids": ids, "turn_id": "delivery"})
            done = _payload(gateway.wait_event("message.complete", session_id=sid))
            assert done["text"] == "Integrated the saved child finding."
            assert done["turn_id"] == "delivery"
            _wait_turn_idle(gateway, sid, "delivery")
            assert gateway.rpc("prompt.submit", {"session_id": sid, "delegation_ids": ids}) == {"status": "no_results"}
            import sqlite3
            with sqlite3.connect(gateway.hermes_home / "potato-delegations.db") as db:
                assert db.execute("SELECT delivery FROM units").fetchone()[0] == "delivered"
                saved = json.loads(db.execute("SELECT result FROM children").fetchone()[0])
                assert saved["status"] == "completed"
                assert "Retained child finding" in saved["summary"]


@pytest.mark.parametrize("read_count", [1, 2])
def test_parent_reads_completed_children_before_notification(tmp_path: Path, read_count: int) -> None:
    import sqlite3

    plans = [{"kind": "tool", "name": "delegate_task", "call_id": f"read-result-{i}",
              "arguments": {"action": "result", "subagent_id": f"saved-child-{i}"}}
             for i in range(read_count)]
    plans.append({"kind": "text", "text": "The parent answer is complete."})
    if read_count == 1:
        plans.append({"kind": "reasoning", "status": "completed"})
    with MockProvider(plans) as provider:
        with GatewayProcess(tmp_path / "gateway", provider, api_mode="codex_responses") as gateway:
            created = _create_session(gateway)
            sid = created["session_id"]
            gateway.rpc("session.title", {"session_id": sid, "title": "Result delivery regression"})
            assert gateway.rpc("prompt.submit", {"session_id": sid, "delegation_ids": ["initialize-ledger"]}) == {"status": "no_results"}
            ledger = gateway.hermes_home / "potato-delegations.db"
            # Seed completed workers; result reads and notification turns use the real runtime.
            with sqlite3.connect(ledger) as db:
                db.execute("""INSERT INTO units(id,owner,worker,created,finished,delivery)
                              VALUES('saved-unit',?,'finished-worker',?,?,'pending')""",
                           (created["stored_session_id"], time.time(), time.time()))
                for i in range(2):
                    db.execute("""INSERT INTO children(id,unit_id,task_index,goal,status,result)
                                  VALUES(?,'saved-unit',?,?,'completed',?)""",
                               (f"saved-child-{i}", i, f"task {i}",
                                json.dumps({"status": "completed", "summary": f"finding {i}"})))

            gateway.rpc("prompt.submit", {"session_id": sid, "text": "Use the saved child findings.",
                                          "turn_id": "parent-read", "delegation_delivery": True})
            done = _payload(gateway.wait_event("message.complete", session_id=sid))
            _wait_turn_idle(gateway, sid, "parent-read")
            assert done["status"] == "complete", gateway.diagnostics()
            assert done["text"] == "The parent answer is complete."
            with sqlite3.connect(ledger) as db:
                flags = [r[0] for r in db.execute("SELECT read_at IS NOT NULL FROM children ORDER BY task_index")]
            assert flags == [True, read_count == 2]

            submit = gateway.rpc("prompt.submit", {"session_id": sid, "delegation_ids": ["saved-unit"],
                                                   "turn_id": "unread-delivery"})
            if read_count == 2:
                assert submit == {"status": "no_results"}
            else:
                assert submit == {"status": "streaming"}
                done = _payload(gateway.wait_event("message.complete", session_id=sid))
                _wait_turn_idle(gateway, sid, "unread-delivery")
                assert done["status"] == "complete", gateway.diagnostics()
                assert done["text"] == ""
                assert done["reasoning"] == "No additional answer is needed."
                last_request = provider.state.requests[-1]
                notice = next(item for item in reversed(last_request["input"]) if item.get("role") == "user")
                notice_text = json.dumps(notice, ensure_ascii=False)
                assert "saved-child-1" in notice_text
                assert "saved-child-0" not in notice_text
            assert provider.state.streaming_request_count == len(plans)
            assert gateway.rpc("prompt.submit", {"session_id": sid, "delegation_ids": ["saved-unit"]}) == {"status": "no_results"}
            with sqlite3.connect(ledger) as db:
                assert db.execute("SELECT delivery FROM units WHERE id='saved-unit'").fetchone()[0] == "delivered"
                assert db.execute("SELECT COUNT(*) FROM children WHERE read_at IS NULL").fetchone()[0] == 0


@pytest.mark.parametrize("expire", [False, True])
def test_background_child_approval_after_parent_completion(tmp_path: Path, expire: bool) -> None:
    def plan(body):
        messages = body["messages"]
        last_user = next(m["content"] for m in reversed(messages) if m["role"] == "user")
        if last_user == "child-approval":
            if messages[-1]["role"] == "tool":
                return {"kind": "text", "text": "Retained findings after the command was denied."}
            return {"kind": "tool", "command": "rm -rf ./approval-target"}
        if "Subagent results" in str(last_user):
            return {"kind": "text", "text": "Received the child approval outcome."}
        if messages[-1]["role"] == "tool":
            return {"kind": "text", "text": "Parent finished independent work."}
        return {"kind": "tool", "name": "delegate_task", "arguments": {"goal": "child-approval"}}

    with MockProvider([]) as provider:
        provider.state.plan_selector = plan
        with GatewayProcess(tmp_path / "gateway", provider, gateway_timeout=2 if expire else 15) as gateway:
            target = gateway.work / "approval-target"
            target.mkdir()
            (target / "keep").write_text("keep")
            sid = _create_session(gateway)["session_id"]
            gateway.rpc("prompt.submit", {"session_id": sid, "text": "dispatch", "turn_id": "parent", "delegation_delivery": True})
            done = _payload(gateway.wait_event("message.complete", session_id=sid))
            assert done["text"] == "Parent finished independent work.", gateway.diagnostics()
            approval = _payload(gateway.wait_event("approval.request", session_id=sid))
            assert approval["subagent_id"]
            params = {"session_id": sid, "subagent_id": approval["subagent_id"],
                      "approval_id": approval["approval_id"], "choice": "deny"}
            assert gateway.rpc("approval.respond", {**params, "approval_id": "wrong-token"})["resolved"] == 0
            if expire:
                expired = _payload(gateway.wait_event("approval.expired", session_id=sid))
                assert expired["approval_id"] == approval["approval_id"]
                assert expired["subagent_id"] == approval["subagent_id"]
                assert gateway.rpc("approval.respond", params)["resolved"] == 0
            else:
                assert gateway.rpc("approval.respond", params)["resolved"] == 1
            ready = _payload(gateway.wait_event("delegation.ready", session_id=sid))
            gateway.rpc("prompt.submit", {"session_id": sid, "delegation_ids": ready["delegation_ids"], "turn_id": "delivery"})
            assert _payload(gateway.wait_event("message.complete", session_id=sid))["text"] == "Received the child approval outcome."
            assert (target / "keep").read_text() == "keep"



def test_gateway_without_background_consumer_keeps_synchronous_results(tmp_path: Path) -> None:
    def plan(body):
        messages = body["messages"]
        last_user = next(m["content"] for m in reversed(messages) if m["role"] == "user")
        if last_user == "legacy-child":
            return {"kind": "text", "text": "Synchronous child result."}
        if messages[-1]["role"] == "tool":
            result = json.loads(messages[-1]["content"])
            assert result["results"][0]["summary"] == "Synchronous child result."
            return {"kind": "text", "text": "Parent received synchronous results."}
        return {"kind": "tool", "name": "delegate_task", "arguments": {"goal": "legacy-child"}}

    with MockProvider([]) as provider:
        provider.state.plan_selector = plan
        with GatewayProcess(tmp_path / "gateway", provider) as gateway:
            sid = _create_session(gateway)["session_id"]
            gateway.rpc("prompt.submit", {"session_id": sid, "text": "legacy-client"})
            done = _payload(gateway.wait_event("message.complete", session_id=sid))
            assert done["text"] == "Parent received synchronous results.", gateway.diagnostics()
