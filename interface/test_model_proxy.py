from __future__ import annotations

import importlib
import json
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import yaml

from fastapi.testclient import TestClient


def _write_configs(tmp_path: Path) -> tuple[Path, Path]:
    mapping_path = tmp_path / "users_mapping.yaml"
    proxy_path = tmp_path / "model_proxy.yaml"
    home_dir = tmp_path / "hmx_alice"
    mapping_path.write_text(
        f"""
start_port: 8643
hermes:
  model_catalog: true
users:
  - username: alice
    email: alice@example.com
    display_name: Alice
    linux_user: hmx_alice
    home_dir: {home_dir}
    hermes_home: {home_dir / ".hermes"}
    workdir: {home_dir / "work"}
    api_port: 8655
    api_key: sk-user
    model_proxy_token: pmp_alice_0123456789abcdefghijklmnopqrstuvwxyz
    systemd_service: hermes-alice.service
""".lstrip(),
        encoding="utf-8",
    )
    catalog = {
        "schema_version": 2, "catalog_signing_key": "test-key-" + "s" * 64,
        "primary_option_id": "Main", "default_option_id": "Fast",
        "backends": {}, "options": {},
    }
    for name, backend, model in (("Main", "primary", "gpt-5.4"), ("Fast", "fast", "gpt-5.4-mini"), ("Alt", "alt", "gpt-5.4")):
        catalog["backends"][backend] = {
            "model": model, "base_url": f"https://{backend}.example/v1", "api_key": f"sk-{backend}",
            "api_mode": "chat_completions",
        }
        catalog["options"][name] = {"display_name": name, "backend": backend, "context_length": 128000, "reasoning_effort": "medium"}
    proxy_path.write_text(yaml.safe_dump(catalog, sort_keys=False), encoding="utf-8")
    proxy_path.chmod(0o600)
    return mapping_path, proxy_path


def _client(tmp_path: Path, monkeypatch, *, primary_api_mode="chat_completions"):
    mapping_path, proxy_path = _write_configs(tmp_path)
    catalog = yaml.safe_load(proxy_path.read_text())
    catalog["backends"]["primary"]["api_mode"] = primary_api_mode
    proxy_path.write_text(yaml.safe_dump(catalog, sort_keys=False))
    monkeypatch.delenv("CREDENTIALS_DIRECTORY", raising=False)
    monkeypatch.delenv("INTERFACE_ENVIRONMENT", raising=False)
    monkeypatch.delenv("POTATO_DAILY_UPDATES_MODEL_PROXY_TOKEN", raising=False)
    monkeypatch.delenv("POTATO_DAILY_UPDATES_MODEL_PROXY_TOKEN_FILE", raising=False)
    monkeypatch.setenv("POTATO_AGENT_MAPPING_PATH", str(mapping_path))
    monkeypatch.setenv("POTATO_MODEL_PROXY_CONFIG_PATH", str(proxy_path))
    monkeypatch.setenv(
        "POTATO_MODEL_PROXY_USAGE_DB", str(tmp_path / "usage.db")
    )
    import interface.model_proxy as model_proxy

    importlib.reload(model_proxy)
    return TestClient(model_proxy.app), model_proxy


def _configure_daily_updates_credential(
    tmp_path: Path, monkeypatch, token: str
) -> None:
    credentials_dir = tmp_path / "credentials"
    credentials_dir.mkdir()
    credential_path = credentials_dir / "daily-updates-model-proxy-token"
    credential_path.write_text(f"{token}\n", encoding="utf-8")
    credential_path.chmod(0o440)
    credentials_dir.chmod(0o550)
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(credentials_dir))


def _usage_rows(tmp_path: Path) -> list[dict]:
    db_path = tmp_path / "usage.db"
    if not db_path.exists():
        return []
    with sqlite3.connect(str(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        return [
            dict(row)
            for row in conn.execute(
                "select * from model_proxy_usage_requests order by started_at, id"
            ).fetchall()
        ]


def test_proxy_rejects_missing_or_invalid_token(monkeypatch, tmp_path) -> None:
    client, _ = _client(tmp_path, monkeypatch)

    assert client.get("/v1/models").status_code == 401
    assert client.get(
        "/v1/models", headers={"authorization": "Bearer wrong-token"}
    ).status_code == 401
    assert client.get(
        "/v1/models", headers={"authorization": "Bearer alice-local-token"}
    ).status_code == 401


def test_proxy_refuses_legacy_quick_start_token(tmp_path, monkeypatch) -> None:
    client, _ = _client(tmp_path, monkeypatch)
    mapping_path = Path(os.environ["POTATO_AGENT_MAPPING_PATH"])
    mapping = yaml.safe_load(mapping_path.read_text())
    entry = mapping["users"][0]
    entry["username"] = "temp_1234567890_0123abcd"
    headers = {"Authorization": f"Bearer {entry['model_proxy_token']}"}
    # A formal account can have a similar username.
    mapping_path.write_text(yaml.safe_dump(mapping))
    assert client.get("/v1/models", headers=headers).status_code == 200

    entry["email"] = f"{entry['username']}@temporary.potato-agent.local"
    mapping_path.write_text(yaml.safe_dump(mapping))
    assert client.get("/v1/models", headers=headers).status_code == 401
    assert client.post("/v1/chat/completions", headers=headers, json={}).status_code == 401


def test_proxy_config_error_does_not_echo_yaml_or_key(monkeypatch, tmp_path) -> None:
    client, _ = _client(tmp_path, monkeypatch)
    proxy_path = Path(os.environ["POTATO_MODEL_PROXY_CONFIG_PATH"])
    proxy_path.write_text(
        "models:\n  - api_key: [sk-must-not-escape\n", encoding="utf-8"
    )

    response = client.get(
        "/v1/models",
        headers={
            "authorization": "Bearer pmp_alice_0123456789abcdefghijklmnopqrstuvwxyz"
        },
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Model proxy is unavailable"}
    assert "sk-must-not-escape" not in response.text


def test_proxy_lists_authorized_models_without_api_keys(monkeypatch, tmp_path) -> None:
    client, _ = _client(tmp_path, monkeypatch)
    response = client.get(
        "/v1/models", headers={"authorization": "Bearer pmp_alice_0123456789abcdefghijklmnopqrstuvwxyz"}
    )

    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()["data"]] == [
        "Main",
        "Fast",
        "Alt",
    ]
    assert "sk-primary" not in response.text
    assert "https://primary.example" not in response.text


def test_daily_updates_service_lists_only_primary_model(
    monkeypatch, tmp_path
) -> None:
    client, _ = _client(tmp_path, monkeypatch)
    service_token = "daily-updates-service-token-0123456789"
    _configure_daily_updates_credential(tmp_path, monkeypatch, service_token)

    response = client.get(
        "/v1/models",
        headers={"authorization": f"Bearer {service_token}"},
    )

    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()["data"]] == ["Main"]

    forbidden = client.get(
        "/v1/models/Fast",
        headers={"authorization": f"Bearer {service_token}"},
    )
    assert forbidden.status_code == 403


def test_daily_updates_service_rejects_non_primary_model(
    monkeypatch, tmp_path
) -> None:
    client, _ = _client(tmp_path, monkeypatch)
    service_token = "daily-updates-service-token-0123456789"
    _configure_daily_updates_credential(tmp_path, monkeypatch, service_token)

    response = client.post(
        "/v1/chat/completions",
        headers={"authorization": f"Bearer {service_token}"},
        json={"model": "Fast", "messages": []},
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "Model is not allowed"}


def test_daily_updates_service_has_independent_usage_and_quota_identity(
    monkeypatch, tmp_path
) -> None:
    client, model_proxy = _client(tmp_path, monkeypatch)
    service_token = "daily-updates-service-token-0123456789"
    _configure_daily_updates_credential(tmp_path, monkeypatch, service_token)
    model_proxy.token_usage_store.set_user_quota(
        "alice",
        total_token_limit=0,
        enabled=True,
        period="daily",
        db_path=tmp_path / "usage.db",
    )
    captured = {}

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/json"}

        async def aiter_bytes(self):
            yield b'{"usage":{"prompt_tokens":7,"completion_tokens":3}}'

        async def aclose(self):
            return None

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def build_request(self, method, url, *, content, headers, params):
            captured["headers"] = headers
            return SimpleNamespace()

        async def send(self, request, *, stream):
            return FakeResponse()

        async def aclose(self):
            return None

    monkeypatch.setattr(model_proxy.httpx, "AsyncClient", FakeAsyncClient)

    response = client.post(
        "/v1/chat/completions",
        headers={"authorization": f"Bearer {service_token}"},
        json={"model": "Main", "messages": []},
    )

    assert response.status_code == 200, response.text
    assert captured["headers"]["authorization"] == "Bearer sk-primary"
    assert service_token not in str(captured)
    assert service_token not in response.text
    rows = _usage_rows(tmp_path)
    assert len(rows) == 1
    assert rows[0]["mapping_username"] == "daily-updates-service"
    assert rows[0]["input_tokens"] == 7
    assert rows[0]["output_tokens"] == 3


def test_daily_updates_service_enforces_its_own_quota(
    monkeypatch, tmp_path
) -> None:
    client, model_proxy = _client(tmp_path, monkeypatch)
    service_token = "daily-updates-service-token-0123456789"
    _configure_daily_updates_credential(tmp_path, monkeypatch, service_token)
    model_proxy.token_usage_store.set_user_quota(
        "daily-updates-service",
        total_token_limit=0,
        enabled=True,
        period="daily",
        db_path=tmp_path / "usage.db",
    )

    class UnexpectedAsyncClient:
        def __init__(self, **kwargs):
            raise AssertionError("service quota must run before the upstream request")

    monkeypatch.setattr(model_proxy.httpx, "AsyncClient", UnexpectedAsyncClient)

    response = client.post(
        "/v1/chat/completions",
        headers={"authorization": f"Bearer {service_token}"},
        json={"model": "Main", "messages": []},
    )

    assert response.status_code == 429
    assert response.json() == {"detail": "Model usage quota exceeded"}


def test_daily_updates_service_token_must_not_collide_with_user_token(
    monkeypatch, tmp_path, caplog
) -> None:
    client, _ = _client(tmp_path, monkeypatch)
    colliding_token = "pmp_alice_0123456789abcdefghijklmnopqrstuvwxyz"
    _configure_daily_updates_credential(tmp_path, monkeypatch, colliding_token)

    response = client.get(
        "/v1/models",
        headers={"authorization": f"Bearer {colliding_token}"},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Model proxy is unavailable"}
    assert colliding_token not in response.text
    assert colliding_token not in caplog.text


def test_daily_updates_service_principal_must_not_collide_with_mapping_name(
    monkeypatch, tmp_path, caplog
) -> None:
    client, _ = _client(tmp_path, monkeypatch)
    mapping_path = Path(os.environ["POTATO_AGENT_MAPPING_PATH"])
    mapping_path.write_text(
        mapping_path.read_text(encoding="utf-8").replace(
            "username: alice", "username: daily-updates-service", 1
        ),
        encoding="utf-8",
    )
    mapped_token = "pmp_alice_0123456789abcdefghijklmnopqrstuvwxyz"
    service_token = "daily-updates-service-token-0123456789"
    _configure_daily_updates_credential(tmp_path, monkeypatch, service_token)

    responses = [
        client.get(
            "/v1/models",
            headers={"authorization": f"Bearer {mapped_token}"},
        ),
        client.get(
            "/v1/models",
            headers={"authorization": f"Bearer {service_token}"},
        ),
    ]

    for response in responses:
        assert response.status_code == 503
        assert response.json() == {"detail": "Model proxy is unavailable"}
        assert mapped_token not in response.text
        assert service_token not in response.text
    assert mapped_token not in caplog.text
    assert service_token not in caplog.text
    assert _usage_rows(tmp_path) == []


def test_daily_updates_service_rejects_short_token(
    monkeypatch, tmp_path, caplog
) -> None:
    client, _ = _client(tmp_path, monkeypatch)
    short_token = "too-short"
    _configure_daily_updates_credential(tmp_path, monkeypatch, short_token)

    response = client.get(
        "/v1/models",
        headers={"authorization": f"Bearer {short_token}"},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Model proxy is unavailable"}
    assert short_token not in response.text
    assert short_token not in caplog.text


def test_daily_updates_service_token_is_rejected_from_production_environment(
    monkeypatch, tmp_path, caplog
) -> None:
    client, _ = _client(tmp_path, monkeypatch)
    service_token = "daily-updates-service-token-from-environment"
    monkeypatch.setenv("INTERFACE_ENVIRONMENT", "production")
    monkeypatch.setenv("POTATO_DAILY_UPDATES_MODEL_PROXY_TOKEN", service_token)

    response = client.get(
        "/v1/models",
        headers={"authorization": f"Bearer {service_token}"},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Model proxy is unavailable"}
    assert service_token not in response.text
    assert service_token not in caplog.text


def test_proxy_rejects_unallowed_or_unknown_models(monkeypatch, tmp_path) -> None:
    client, proxy = _client(tmp_path, monkeypatch)

    def forbid_upstream(**_):
        raise AssertionError("Invalid model requests must not contact a provider")

    monkeypatch.setattr(proxy.httpx, "AsyncClient", forbid_upstream)

    forbidden = client.post(
        "/v1/chat/completions",
        headers={"authorization": "Bearer pmp_alice_0123456789abcdefghijklmnopqrstuvwxyz"},
        json={"model": "not-whitelisted", "messages": []},
    )
    assert forbidden.status_code == 503

    proxy_path = Path(os.environ["POTATO_MODEL_PROXY_CONFIG_PATH"])
    catalog = yaml.safe_load(proxy_path.read_text())
    del catalog["options"]["Fast"]
    catalog["default_option_id"] = "Main"
    proxy_path.write_text(yaml.safe_dump(catalog))
    unknown = client.post(
        "/v1/chat/completions",
        headers={"authorization": "Bearer pmp_alice_0123456789abcdefghijklmnopqrstuvwxyz"},
        json={"model": "Fast", "messages": []},
    )
    assert unknown.status_code == 503


def test_proxy_sanitizes_null_required_in_responses_tool_schemas(
    monkeypatch, tmp_path
) -> None:
    client, model_proxy = _client(tmp_path, monkeypatch, primary_api_mode="codex_responses")
    captured = {}

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/json"}

        async def aiter_bytes(self):
            yield b'{"ok":true}'

        async def aclose(self):
            return None

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def build_request(self, method, url, *, content, headers, params):
            captured["content"] = content
            return SimpleNamespace()

        async def send(self, request, *, stream):
            return FakeResponse()

        async def aclose(self):
            return None

    monkeypatch.setattr(model_proxy.httpx, "AsyncClient", FakeAsyncClient)

    response = client.post(
        "/v1/responses",
        headers={"authorization": "Bearer pmp_alice_0123456789abcdefghijklmnopqrstuvwxyz"},
        json={
            "model": "Main",
            "input": [{"role": "user", "content": "hi"}],
            "tools": [
                {
                    "type": "function",
                    "name": "session_search",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string"},
                            "filters": {
                                "type": "object",
                                "properties": {"source": {"type": "string"}},
                                "required": None,
                            },
                        },
                        "required": None,
                    },
                },
                {
                    "type": "function",
                    "name": "valid_tool",
                    "parameters": {
                        "type": "object",
                        "properties": {"path": {"type": "string"}},
                        "required": ["path"],
                    },
                },
            ],
        },
    )

    assert response.status_code == 200, response.text
    forwarded = __import__("json").loads(captured["content"].decode("utf-8"))
    params = forwarded["tools"][0]["parameters"]
    assert params["required"] == []
    assert params["properties"]["filters"]["required"] == []
    assert forwarded["tools"][1]["parameters"]["required"] == ["path"]


def test_proxy_normalizes_malformed_responses_sse_terminal_output(
    monkeypatch, tmp_path
) -> None:
    client, model_proxy = _client(tmp_path, monkeypatch, primary_api_mode="codex_responses")

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "text/event-stream"}

        async def aiter_bytes(self):
            yield (
                b"data: {\"type\":\"response.created\",\"response\":{\"id\":\"resp_1\",\"object\":\"response\",\"status\":\"in_progress\",\"output\":[]}}\n\n"
            )
            yield (
                b"data: {\"type\":\"response.output_text.delta\",\"item_id\":\"msg_1\",\"output_index\":0,\"content_index\":0,\"delta\":\"hello\"}\n\n"
            )
            yield (
                b"data: {\"type\":\"response.completed\",\"response\":{\"id\":\"resp_1\",\"object\":\"response\",\"status\":\"completed\",\"output\":null,\"usage\":{\"input_tokens\":30,\"output_tokens\":8,\"input_tokens_details\":{\"cached_tokens\":10,\"cache_creation_tokens\":2}}}}\n\n"
            )

        async def aclose(self):
            return None

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def build_request(self, method, url, *, content, headers, params):
            return SimpleNamespace()

        async def send(self, request, *, stream):
            return FakeResponse()

        async def aclose(self):
            return None

    monkeypatch.setattr(model_proxy.httpx, "AsyncClient", FakeAsyncClient)

    response = client.post(
        "/v1/responses",
        headers={"authorization": "Bearer pmp_alice_0123456789abcdefghijklmnopqrstuvwxyz"},
        json={"model": "Main", "input": [{"role": "user", "content": "hi"}]},
    )

    assert response.status_code == 200, response.text
    chunks = [
        line[6:]
        for line in response.text.splitlines()
        if line.startswith("data: ") and line[6:] != "[DONE]"
    ]
    completed = __import__("json").loads(chunks[-1])
    assert completed["response"]["output"] == [
        {
            "type": "message",
            "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": "hello"}],
            "id": "msg_1",
        }
    ]
    assert completed["response"]["output_text"] == "hello"
    rows = _usage_rows(tmp_path)
    assert len(rows) == 1
    row = rows[0]
    assert row["endpoint"] == "responses"
    assert row["streaming"] == 1
    assert row["input_tokens"] == 18
    assert row["output_tokens"] == 8
    assert row["cache_read_tokens"] == 10
    assert row["cache_write_tokens"] == 2
    assert row["usage_status"] == "present"


def test_proxy_forwards_original_model_and_upstream_key(monkeypatch, tmp_path) -> None:
    client, model_proxy = _client(tmp_path, monkeypatch)
    captured = {}

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/json"}

        async def aiter_bytes(self):
            yield b'{"ok":true}'

        async def aclose(self):
            return None

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def build_request(self, method, url, *, content, headers, params):
            captured["method"] = method
            captured["url"] = url
            captured["content"] = content
            captured["headers"] = headers
            captured["params"] = dict(params)
            return SimpleNamespace()

        async def send(self, request, *, stream):
            captured["stream"] = stream
            return FakeResponse()

        async def aclose(self):
            return None

    monkeypatch.setattr(model_proxy.httpx, "AsyncClient", FakeAsyncClient)

    response = client.post(
        "/v1/chat/completions",
        headers={"authorization": "Bearer pmp_alice_0123456789abcdefghijklmnopqrstuvwxyz"},
        json={"model": "Fast", "messages": [{"role": "user", "content": "hi"}]},
    )

    assert response.status_code == 200, response.text
    assert captured["url"] == "https://fast.example/v1/chat/completions"
    assert captured["headers"]["authorization"] == "Bearer sk-fast"
    assert b'"model":"gpt-5.4-mini"' in captured["content"]


def test_proxy_records_non_streaming_chat_completion_usage(
    monkeypatch, tmp_path
) -> None:
    client, model_proxy = _client(tmp_path, monkeypatch)

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/json"}

        async def aiter_bytes(self):
            yield json.dumps(
                {
                    "id": "chatcmpl_1",
                    "object": "chat.completion",
                    "model": "gpt-5.4",
                    "choices": [],
                    "usage": {
                        "prompt_tokens": 12,
                        "completion_tokens": 5,
                        "total_tokens": 17,
                        "prompt_tokens_details": {"cached_tokens": 4},
                    },
                }
            ).encode("utf-8")

        async def aclose(self):
            return None

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def build_request(self, method, url, *, content, headers, params):
            return SimpleNamespace()

        async def send(self, request, *, stream):
            return FakeResponse()

        async def aclose(self):
            return None

    monkeypatch.setattr(model_proxy.httpx, "AsyncClient", FakeAsyncClient)

    response = client.post(
        "/v1/chat/completions",
        headers={"authorization": "Bearer pmp_alice_0123456789abcdefghijklmnopqrstuvwxyz"},
        json={"model": "Main", "messages": [{"role": "user", "content": "hi"}]},
    )

    assert response.status_code == 200, response.text
    rows = _usage_rows(tmp_path)
    assert len(rows) == 1
    row = rows[0]
    assert row["mapping_username"] == "alice"
    assert row["endpoint"] == "chat/completions"
    assert row["route_model"] == "Main"
    assert row["upstream_model"] == "gpt-5.4"
    assert row["provider"] == "custom"
    assert row["status_code"] == 200
    assert row["streaming"] == 0
    assert row["input_tokens"] == 8
    assert row["output_tokens"] == 5
    assert row["cache_read_tokens"] == 4
    assert row["cache_write_tokens"] == 0
    assert row["usage_status"] == "present"
    assert json.loads(row["raw_usage_json"]) == {
        "input_tokens": 8,
        "output_tokens": 5,
        "cache_read_tokens": 4,
        "cache_write_tokens": 0,
    }


def test_proxy_records_streaming_chat_completion_final_usage(
    monkeypatch, tmp_path
) -> None:
    client, model_proxy = _client(tmp_path, monkeypatch)

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "text/event-stream"}

        async def aiter_bytes(self):
            yield (
                b"data: {\"id\":\"chunk_1\",\"object\":\"chat.completion.chunk\",\"choices\":[{\"delta\":{\"content\":\"hi\"}}],\"usage\":null}\n\n"
            )
            yield (
                b"data: {\"id\":\"chunk_1\",\"object\":\"chat.completion.chunk\",\"choices\":[],\"usage\":{\"prompt_tokens\":20,\"completion_tokens\":6,\"total_tokens\":26,\"prompt_tokens_details\":{\"cached_tokens\":5,\"cache_write_tokens\":3}}}\n\n"
            )
            yield b"data: [DONE]\n\n"

        async def aclose(self):
            return None

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def build_request(self, method, url, *, content, headers, params):
            return SimpleNamespace()

        async def send(self, request, *, stream):
            return FakeResponse()

        async def aclose(self):
            return None

    monkeypatch.setattr(model_proxy.httpx, "AsyncClient", FakeAsyncClient)

    response = client.post(
        "/v1/chat/completions",
        headers={"authorization": "Bearer pmp_alice_0123456789abcdefghijklmnopqrstuvwxyz"},
        json={
            "model": "Main",
            "stream": True,
            "messages": [{"role": "user", "content": "hi"}],
        },
    )

    assert response.status_code == 200, response.text
    assert "chat.completion.chunk" in response.text
    rows = _usage_rows(tmp_path)
    assert len(rows) == 1
    row = rows[0]
    assert row["streaming"] == 1
    assert row["input_tokens"] == 12
    assert row["output_tokens"] == 6
    assert row["cache_read_tokens"] == 5
    assert row["cache_write_tokens"] == 3
    assert row["usage_status"] == "present"


def test_proxy_records_missing_usage_for_successful_response(
    monkeypatch, tmp_path
) -> None:
    client, model_proxy = _client(tmp_path, monkeypatch)

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/json"}

        async def aiter_bytes(self):
            yield b'{"ok":true}'

        async def aclose(self):
            return None

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def build_request(self, method, url, *, content, headers, params):
            return SimpleNamespace()

        async def send(self, request, *, stream):
            return FakeResponse()

        async def aclose(self):
            return None

    monkeypatch.setattr(model_proxy.httpx, "AsyncClient", FakeAsyncClient)

    response = client.post(
        "/v1/chat/completions",
        headers={"authorization": "Bearer pmp_alice_0123456789abcdefghijklmnopqrstuvwxyz"},
        json={"model": "Main", "messages": [{"role": "user", "content": "hi"}]},
    )

    assert response.status_code == 200, response.text
    rows = _usage_rows(tmp_path)
    assert len(rows) == 1
    row = rows[0]
    assert row["usage_status"] == "missing"
    assert row["input_tokens"] == 0
    assert row["output_tokens"] == 0
    assert row["cache_read_tokens"] == 0
    assert row["cache_write_tokens"] == 0
    assert json.loads(row["raw_usage_json"]) == {}


def test_proxy_does_not_record_upstream_error_usage(monkeypatch, tmp_path) -> None:
    client, model_proxy = _client(tmp_path, monkeypatch)

    class FakeResponse:
        status_code = 500
        headers = {
            "content-type": "application/json",
            "authorization": "Bearer sk-primary",
            "set-cookie": "upstream=sk-primary",
            "x-request-id": "sk-primary",
        }

        async def aiter_bytes(self):
            yield b'{"error":{"message":"authorization failed for sk-primary"}}'

        async def aclose(self):
            return None

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def build_request(self, method, url, *, content, headers, params):
            return SimpleNamespace()

        async def send(self, request, *, stream):
            return FakeResponse()

        async def aclose(self):
            return None

    monkeypatch.setattr(model_proxy.httpx, "AsyncClient", FakeAsyncClient)

    response = client.post(
        "/v1/chat/completions",
        headers={"authorization": "Bearer pmp_alice_0123456789abcdefghijklmnopqrstuvwxyz"},
        json={"model": "Main", "messages": [{"role": "user", "content": "hi"}]},
    )

    assert response.status_code == 500, response.text
    assert response.json() == {
        "error": {
            "message": "Upstream model request failed",
            "type": "upstream_error",
        }
    }
    assert "sk-primary" not in response.text
    assert "authorization" not in response.headers
    assert "set-cookie" not in response.headers
    assert "x-request-id" not in response.headers
    assert _usage_rows(tmp_path) == []


def test_proxy_redacts_upstream_key_and_address_from_success_body_and_headers(
    monkeypatch, tmp_path
) -> None:
    client, model_proxy = _client(tmp_path, monkeypatch)

    class FakeResponse:
        status_code = 200
        headers = {
            "content-type": "application/json",
            "authorization": "Bearer sk-primary",
            "set-cookie": "upstream=sk-primary",
            "x-internal-debug": "sk-primary",
            "x-request-id": "request-sk-primary-primary.example",
            "x-ratelimit-limit-requests": "100",
        }

        async def aiter_bytes(self):
            yield b'{"message":"upstream key sk-pr'
            yield b'imary must not escape", "url":"https://pri'
            yield b'mary.example/v1/responses", "host":"primary.'
            yield b'example", "escaped":"https:\\/\\/primary.example\\/v1"}'

        async def aclose(self):
            return None

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def build_request(self, method, url, *, content, headers, params):
            return SimpleNamespace()

        async def send(self, request, *, stream):
            return FakeResponse()

        async def aclose(self):
            return None

    monkeypatch.setattr(model_proxy.httpx, "AsyncClient", FakeAsyncClient)

    response = client.post(
        "/v1/chat/completions",
        headers={
            "authorization": "Bearer pmp_alice_0123456789abcdefghijklmnopqrstuvwxyz"
        },
        json={"model": "Main", "messages": [{"role": "user", "content": "hi"}]},
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "message": "upstream key [REDACTED] must not escape",
        "url": "[REDACTED]/responses", "host": "[REDACTED]", "escaped": "[REDACTED]",
    }
    assert response.headers["x-request-id"] == "request-[REDACTED]-[REDACTED]"
    assert response.headers["x-ratelimit-limit-requests"] == "100"
    assert "authorization" not in response.headers
    assert "set-cookie" not in response.headers
    assert "x-internal-debug" not in response.headers
    assert "sk-primary" not in response.text
    assert "primary.example" not in response.text


def test_proxy_enforces_enabled_quota_before_upstream_request(
    monkeypatch, tmp_path
) -> None:
    client, model_proxy = _client(tmp_path, monkeypatch)
    model_proxy.token_usage_store.set_user_quota(
        "alice",
        total_token_limit=0,
        enabled=True,
        period="daily",
        db_path=tmp_path / "usage.db",
    )

    class UnexpectedAsyncClient:
        def __init__(self, **kwargs):
            raise AssertionError("quota enforcement must run before creating a client")

    monkeypatch.setattr(model_proxy.httpx, "AsyncClient", UnexpectedAsyncClient)
    response = client.post(
        "/v1/chat/completions",
        headers={
            "authorization": "Bearer pmp_alice_0123456789abcdefghijklmnopqrstuvwxyz"
        },
        json={"model": "Main", "messages": [{"role": "user", "content": "hi"}]},
    )

    assert response.status_code == 429
    assert response.json() == {"detail": "Model usage quota exceeded"}
    assert int(response.headers["retry-after"]) > 0


def test_proxy_usage_record_failure_does_not_break_response(
    monkeypatch, tmp_path
) -> None:
    client, model_proxy = _client(tmp_path, monkeypatch)

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/json"}

        async def aiter_bytes(self):
            yield b'{"usage":{"prompt_tokens":3,"completion_tokens":2,"total_tokens":5}}'

        async def aclose(self):
            return None

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def build_request(self, method, url, *, content, headers, params):
            return SimpleNamespace()

        async def send(self, request, *, stream):
            return FakeResponse()

        async def aclose(self):
            return None

    def fail_record_usage_request(**kwargs):
        raise RuntimeError("database is busy")

    monkeypatch.setattr(model_proxy.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(
        model_proxy.token_usage_store,
        "record_usage_request",
        fail_record_usage_request,
    )

    response = client.post(
        "/v1/chat/completions",
        headers={"authorization": "Bearer pmp_alice_0123456789abcdefghijklmnopqrstuvwxyz"},
        json={"model": "Main", "messages": [{"role": "user", "content": "hi"}]},
    )

    assert response.status_code == 200, response.text
    assert response.json()["usage"]["total_tokens"] == 5


def test_proxy_routes_duplicate_upstream_models_by_name(monkeypatch, tmp_path) -> None:
    client, model_proxy = _client(tmp_path, monkeypatch)
    captured = {}

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/json"}

        async def aiter_bytes(self):
            yield b'{"ok":true}'

        async def aclose(self):
            return None

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def build_request(self, method, url, *, content, headers, params):
            captured["url"] = url
            captured["content"] = content
            captured["headers"] = headers
            return SimpleNamespace()

        async def send(self, request, *, stream):
            return FakeResponse()

        async def aclose(self):
            return None

    monkeypatch.setattr(model_proxy.httpx, "AsyncClient", FakeAsyncClient)

    response = client.post(
        "/v1/chat/completions",
        headers={"authorization": "Bearer pmp_alice_0123456789abcdefghijklmnopqrstuvwxyz"},
        json={"model": "Alt", "messages": [{"role": "user", "content": "hi"}]},
    )

    assert response.status_code == 200, response.text
    assert captured["url"] == "https://alt.example/v1/chat/completions"
    assert captured["headers"]["authorization"] == "Bearer sk-alt"
    assert b'"model":"gpt-5.4"' in captured["content"]
