"""Tests for the OneMind direct-connect chat SSE proxy."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from octop.api.routers import onemind_chat
from octop.config import OctopConfig
from octop.infra.connectors.service import ConnectorService
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.connectors import ConnectorRepo
from octop.infra.db.repos.secrets import SecretRepo
from octop.infra.db.repos.settings import SettingsRepo
from octop.infra.errors import OctopError

CREDS_KB = {
    "base_url": "http://127.0.0.1:8084/api-kbflow/v1",
    "api_key": "app-test",
    "app_id": "app-1",
}
CREDS_BI = {
    "base_url": "http://127.0.0.1:8084/api-dbset/v1",
    "api_key": "dbset-test",
    "db_set_id": "ds-1",
}


def _data(obj: dict[str, Any]) -> str:
    return "data: " + json.dumps(obj, ensure_ascii=False)


class _FakeStreamResp:
    def __init__(self, lines: list[str], status: int = 200) -> None:
        self._lines = lines
        self.status_code = status

    async def __aenter__(self) -> _FakeStreamResp:
        return self

    async def __aexit__(self, *args: Any) -> bool:
        return False

    async def aiter_lines(self):
        for line in self._lines:
            yield line

    async def aread(self) -> bytes:
        return b""


class _FakePostResp:
    def __init__(self, data: dict[str, Any], status: int = 200) -> None:
        self._data = data
        self.status_code = status

    def json(self) -> dict[str, Any]:
        return self._data


class _FakeAsyncClient:
    stream_lines: list[str] = []
    stream_status: int = 200
    post_data: dict[str, Any] = {"session_id": "sess-1"}
    get_data: Any = {}
    get_status: int = 200
    captured: dict[str, Any] = {}
    get_calls: list[dict[str, Any]] = []
    post_calls: list[dict[str, Any]] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def __aenter__(self) -> _FakeAsyncClient:
        return self

    async def __aexit__(self, *args: Any) -> bool:
        return False

    def stream(self, method: str, url: str, **kwargs: Any) -> _FakeStreamResp:
        _FakeAsyncClient.captured = {
            "url": url,
            "json": kwargs.get("json"),
            "headers": kwargs.get("headers"),
        }
        return _FakeStreamResp(_FakeAsyncClient.stream_lines, _FakeAsyncClient.stream_status)

    async def post(self, url: str, **kwargs: Any) -> _FakePostResp:
        _FakeAsyncClient.post_calls.append({"url": url, "json": kwargs.get("json")})
        return _FakePostResp(_FakeAsyncClient.post_data)

    async def get(self, url: str, **kwargs: Any) -> _FakePostResp:
        _FakeAsyncClient.get_calls.append({"url": url, "headers": kwargs.get("headers")})
        return _FakePostResp(_FakeAsyncClient.get_data, _FakeAsyncClient.get_status)


@pytest.fixture
def fake_http(monkeypatch: pytest.MonkeyPatch):
    _FakeAsyncClient.stream_lines = []
    _FakeAsyncClient.stream_status = 200
    _FakeAsyncClient.post_data = {"session_id": "sess-1"}
    _FakeAsyncClient.get_data = {}
    _FakeAsyncClient.get_status = 200
    _FakeAsyncClient.captured = {}
    _FakeAsyncClient.get_calls = []
    _FakeAsyncClient.post_calls = []
    monkeypatch.setattr(onemind_chat.httpx, "AsyncClient", _FakeAsyncClient)
    return _FakeAsyncClient


def _events(raw: list[str]) -> list[dict[str, Any]]:
    out = []
    for chunk in raw:
        assert chunk.startswith("data: ")
        out.append(json.loads(chunk[6:].strip()))
    return out


def test_parse_data_line_variants() -> None:
    assert onemind_chat._parse_data_line('data: {"type":"x"}') == {"type": "x"}
    assert onemind_chat._parse_data_line("event: message") is None
    assert onemind_chat._parse_data_line("data: [DONE]") is None
    assert onemind_chat._parse_data_line("data: not-json") is None
    assert onemind_chat._parse_data_line("data: ") is None


def test_chatbi_completed_events_extracts_three_functions() -> None:
    result = {
        "id": "resp-1",
        "message_id": "msg-1",
        "metadata": {"session_id": "sess-9"},
        "output": [
            {"type": "message", "content": []},
            {
                "type": "function_call",
                "name": "render_chatbi_result",
                "arguments": json.dumps(
                    {
                        "sql": ["SELECT 1"],
                        "last_sql": "SELECT 1",
                        "df": [[{"项目": "A", "数量": 3}]],
                        "row_count": 1,
                        "resultTotalRows": 1,
                        "resultTruncated": False,
                    }
                ),
            },
            {
                "type": "function_call",
                "name": "render_echart_result",
                "arguments": json.dumps(
                    {"option": [{"option_type": "bar_horizontal", "series": []}]}
                ),
            },
            {
                "type": "function_call",
                "name": "suggest_follow_up_questions",
                "arguments": json.dumps({"questions": ["q1", "q2"]}),
            },
        ],
    }
    evts = _events(onemind_chat._chatbi_completed_events(result, None))
    types = [e["type"] for e in evts]
    assert types == ["result", "chart", "followups", "done"]
    assert evts[0]["df"] == [{"项目": "A", "数量": 3}]
    assert evts[0]["sql"] == ["SELECT 1"]
    assert evts[1]["option"][0]["option_type"] == "bar_horizontal"
    assert evts[2]["questions"] == ["q1", "q2"]
    assert evts[3]["session_id"] == "sess-9"
    assert evts[3]["message_id"] == "msg-1"


async def test_kbflow_events_streams_delta_and_citations(fake_http) -> None:
    fake_http.stream_lines = [
        _data({"type": "response.created"}),
        _data({"type": "response.output_text.delta", "delta": "你好"}),
        _data({"type": "response.output_text.delta", "delta": "世界"}),
        _data(
            {
                "type": "response.completed",
                "response": {
                    "id": "r1",
                    "message_id": "m1",
                    "metadata": {
                        "conversation_id": "conv-1",
                        "kb_retrieval": {
                            "chunks": [
                                {
                                    "content": "原文片段",
                                    "metadata": {
                                        "doc_name": "监理规范.pdf",
                                        "doc_id": "doc-9",
                                        "score": 0.9,
                                        "segment_id": "s1",
                                    },
                                }
                            ]
                        },
                    },
                },
            }
        ),
    ]
    evts = _events([e async for e in onemind_chat._kbflow_events(CREDS_KB, "问题", None)])
    assert evts[0] == {"type": "delta", "text": "你好"}
    assert evts[1] == {"type": "delta", "text": "世界"}
    assert evts[2]["type"] == "citations"
    assert evts[2]["chunks"][0]["doc_name"] == "监理规范.pdf"
    assert evts[2]["chunks"][0]["doc_id"] == "doc-9"
    assert evts[3]["type"] == "done"
    assert evts[3]["conversation_id"] == "conv-1"
    assert fake_http.captured["url"].endswith("/kb_qa/site/responses")
    assert fake_http.captured["json"]["app_id"] == "app-1"
    # Without enable_memory the platform returns a conversation_id but stores
    # nothing, so follow-up turns lose all context.
    assert fake_http.captured["json"]["enable_memory"] is True
    assert fake_http.captured["headers"]["Authorization"] == "Bearer app-test"


async def test_kbflow_events_error_status(fake_http) -> None:
    fake_http.stream_status = 500
    evts = _events([e async for e in onemind_chat._kbflow_events(CREDS_KB, "q", None)])
    assert evts == [{"type": "error", "message": "platform HTTP 500"}]


async def test_chatbi_events_progress_and_create_session(fake_http) -> None:
    fake_http.stream_lines = [
        _data(
            {
                "type": "response.chatbi.progress",
                "step": "tool",
                "phase": "done",
                "label": "执行SQL",
                "tool": "search_table_schema",
                "content": "done",
            }
        ),
        _data({"type": "response.output_text.delta", "delta": "答案"}),
        _data(
            {
                "type": "response.completed",
                "response": {
                    "id": "r2",
                    "metadata": {"session_id": "sess-1"},
                    "output": [
                        {
                            "type": "function_call",
                            "name": "suggest_follow_up_questions",
                            "arguments": json.dumps({"questions": ["追问"]}),
                        }
                    ],
                },
            }
        ),
    ]
    evts = _events([e async for e in onemind_chat._chatbi_events(CREDS_BI, "问数", None)])
    types = [e["type"] for e in evts]
    assert types == ["progress", "delta", "followups", "done"]
    assert evts[0]["label"] == "执行SQL"
    assert evts[3]["session_id"] == "sess-1"
    assert fake_http.captured["json"]["session_id"] == "sess-1"
    assert fake_http.captured["headers"]["X-Chatbi-Db-Set-Id"] == "ds-1"


async def test_chatbi_events_keeps_existing_session(fake_http) -> None:
    fake_http.stream_lines = [_data({"type": "response.completed", "response": {"output": []}})]
    evts = _events([e async for e in onemind_chat._chatbi_events(CREDS_BI, "q", "existing-sess")])
    assert evts[-1]["type"] == "done"
    assert fake_http.captured["json"]["session_id"] == "existing-sess"


def test_resolve_creds_missing_raises() -> None:
    class _Row:
        kind = "other"
        instance_id = "x"

    class _Svc:
        def __init__(self, **kwargs: Any) -> None:
            pass

        def list_user_instances(self, *a: Any, **k: Any) -> list:
            return []

        def list_kind_instances(self, *a: Any, **k: Any) -> list:
            return [_Row()]

        def decrypt(self, instance_id: str) -> dict:
            return {}

    class _Services:
        class repos:
            connector_repo = None

        secret_repo = None
        settings_repo = None
        config = None

    class _Server:
        services = _Services()

    class _User:
        id = 1

    import octop.api.routers.onemind_chat as mod

    orig = mod.ConnectorService
    mod.ConnectorService = _Svc  # type: ignore[assignment]
    try:
        with pytest.raises(OctopError):
            mod._resolve_creds(_Server(), _User(), "onemind-kbflow")  # type: ignore[arg-type]
    finally:
        mod.ConnectorService = orig


DOC_RECORD = {
    "doc_id": "doc-1",
    "file_name": "安全工作指引.docx",
    "file_extension": "docx",
    "md5_hash": "md5-1",
    "storage_path": "__kb_root__/base/file.docx",
}
PREVIEW_PAYLOAD = {
    "converted_file_url": "/storage/file/x/source.pdf?X-Amz-Signature=s",
    "preview_file_extension": ".pdf",
    "md_content": None,
}


async def test_doc_preview_resolves_relative_url(fake_http) -> None:
    fake_http.get_data = DOC_RECORD
    fake_http.post_data = PREVIEW_PAYLOAD
    result = await onemind_chat._doc_preview(CREDS_KB, "doc-1")
    assert result == {
        "doc_id": "doc-1",
        "file_name": "安全工作指引.docx",
        "file_url": "http://127.0.0.1:8084/storage/file/x/source.pdf?X-Amz-Signature=s",
        "preview_file_extension": ".pdf",
        "md_content": None,
        "images": {},
    }
    assert fake_http.get_calls[0]["url"].endswith("/kb_qa/site/queryDoc/doc-1")
    assert fake_http.get_calls[0]["headers"]["Authorization"] == "Bearer app-test"
    assert fake_http.post_calls[0]["url"].endswith("/kb_qa/site/mineru_preview")
    assert fake_http.post_calls[0]["json"] == {
        "storage_path": "__kb_root__/base/file.docx",
        "file_name": "安全工作指引.docx",
        "file_extension": "docx",
        "md5": "md5-1",
        "doc_id": "doc-1",
    }


async def test_doc_preview_keeps_absolute_url_and_md_content(fake_http) -> None:
    fake_http.get_data = DOC_RECORD
    fake_http.post_data = {
        "converted_file_url": "http://172.18.101.111:8801/storage/file/x/source.xlsx?sig=1",
        "preview_file_extension": ".xlsx",
        "md_content": "| a | b |\n| - | - |\n| 1 | 2 |",
    }
    result = await onemind_chat._doc_preview(CREDS_KB, "doc-1")
    assert result["file_url"] == "http://172.18.101.111:8801/storage/file/x/source.xlsx?sig=1"
    assert result["preview_file_extension"] == ".xlsx"
    assert result["md_content"].startswith("| a | b |")


async def test_doc_preview_querydoc_http_error(fake_http) -> None:
    fake_http.get_status = 401
    with pytest.raises(OctopError) as exc:
        await onemind_chat._doc_preview(CREDS_KB, "doc-1")
    assert exc.value.status == 502


async def test_doc_preview_missing_storage_path(fake_http) -> None:
    fake_http.get_data = {"doc_id": "doc-1"}
    with pytest.raises(OctopError):
        await onemind_chat._doc_preview(CREDS_KB, "doc-1")


async def test_doc_preview_missing_converted_url(fake_http) -> None:
    fake_http.get_data = DOC_RECORD
    fake_http.post_data = {"preview_file_extension": ".pdf"}
    with pytest.raises(OctopError):
        await onemind_chat._doc_preview(CREDS_KB, "doc-1")


async def test_doc_preview_rejects_non_http_scheme(fake_http) -> None:
    fake_http.get_data = DOC_RECORD
    fake_http.post_data = {"converted_file_url": "javascript:alert(1)"}
    with pytest.raises(OctopError):
        await onemind_chat._doc_preview(CREDS_KB, "doc-1")


async def test_doc_preview_platform_error_code(fake_http) -> None:
    fake_http.get_data = DOC_RECORD
    fake_http.post_data = {"code": 500, "message": "boom"}
    with pytest.raises(OctopError) as exc:
        await onemind_chat._doc_preview(CREDS_KB, "doc-1")
    assert "boom" in str(exc.value)


async def test_doc_preview_collects_image_urls(fake_http) -> None:
    fake_http.get_data = DOC_RECORD
    fake_http.post_data = {
        "converted_file_url": "/storage/file/x/source.pdf?X-Amz-Signature=s",
        "preview_file_extension": ".pdf",
        "content": {
            "pdf_info": [
                {
                    "preproc_blocks": [
                        {
                            "type": "image",
                            "lines": [
                                {
                                    "spans": [
                                        {
                                            "type": "image",
                                            "image_path": (
                                                "/storage/file/x/file/auto/images/abc.jpg"
                                                "?X-Amz-Signature=img1"
                                            ),
                                        }
                                    ]
                                }
                            ],
                        },
                        # Bare file names (no storage path) are not resolvable.
                        {"spans": [{"image_path": "bare.jpg"}]},
                        # Unsigned storage paths would 403 in the browser.
                        {"spans": [{"image_path": "/storage/file/x/images/unsigned.jpg"}]},
                    ]
                }
            ]
        },
    }
    result = await onemind_chat._doc_preview(CREDS_KB, "doc-1")
    assert result["images"] == {
        "abc.jpg": "http://127.0.0.1:8084/storage/file/x/file/auto/images/abc.jpg?X-Amz-Signature=img1"
    }


def _shared_connector_server(tmp_path: Path, *, shared: bool) -> tuple[Any, Any]:
    """A server whose only kbflow instance belongs to admin (user 1)."""
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    with pool.transaction() as conn:
        conn.execute(
            "INSERT INTO users(id,username,password_hash,role,created_at) "
            "VALUES (1,'admin','x','admin',1)"
        )
        conn.execute(
            "INSERT INTO users(id,username,password_hash,role,created_at) "
            "VALUES (2,'guest','x','user',1)"
        )
    repo = ConnectorRepo(pool)
    repo.create(
        instance_id="kb-admin",
        user_id=1,
        kind="onemind-kbflow",
        display_name="Knowledge QA",
        mcp_server_name="onemind-kbflow__kb-admin",
        shared=shared,
    )
    secret_repo = SecretRepo(pool)
    settings_repo = SettingsRepo(pool)
    config = OctopConfig()
    svc = ConnectorService(
        repo=repo, secret_repo=secret_repo, settings_repo=settings_repo, config=config
    )
    svc.encrypt_and_store(
        instance_id="kb-admin",
        payload={"base_url": "http://kb.internal/api-kbflow/v1", "api_key": "shared-key"},
    )

    repos = SimpleNamespace(connector_repo=repo)
    services = SimpleNamespace(
        repos=repos, secret_repo=secret_repo, settings_repo=settings_repo, config=config
    )
    return SimpleNamespace(services=services), SimpleNamespace(id=2)


def test_resolve_creds_uses_shared_instance_of_another_user(tmp_path: Path) -> None:
    """A shared connector must serve non-owner users (regression: was 404)."""
    server, user = _shared_connector_server(tmp_path, shared=True)
    creds = onemind_chat._resolve_creds(server, user, "onemind-kbflow")  # type: ignore[arg-type]
    assert creds["base_url"] == "http://kb.internal/api-kbflow/v1"
    assert creds["api_key"] == "shared-key"


def test_resolve_creds_uses_private_instance_of_another_user(tmp_path: Path) -> None:
    """The QA menus are wired to the platform connectors, not to expert binding.

    Ownership and the shared flag must not gate them: whoever configured kbflow
    serves every signed-in user.
    """
    server, user = _shared_connector_server(tmp_path, shared=False)
    creds = onemind_chat._resolve_creds(server, user, "onemind-kbflow")  # type: ignore[arg-type]
    assert creds["base_url"] == "http://kb.internal/api-kbflow/v1"
    assert creds["api_key"] == "shared-key"


def test_resolve_creds_prefers_own_instance(tmp_path: Path) -> None:
    """A personal endpoint still wins over someone else's platform instance."""
    server, user = _shared_connector_server(tmp_path, shared=True)
    repo = server.services.repos.connector_repo
    svc = ConnectorService(
        repo=repo,
        secret_repo=server.services.secret_repo,
        settings_repo=server.services.settings_repo,
        config=server.services.config,
    )
    repo.create(
        instance_id="kb-guest",
        user_id=2,
        kind="onemind-kbflow",
        display_name="Guest Knowledge QA",
        mcp_server_name="onemind-kbflow__kb-guest",
        shared=False,
    )
    svc.encrypt_and_store(
        instance_id="kb-guest",
        payload={"base_url": "http://guest.internal/api-kbflow/v1", "api_key": "own-key"},
    )
    creds = onemind_chat._resolve_creds(server, user, "onemind-kbflow")  # type: ignore[arg-type]
    assert creds["base_url"] == "http://guest.internal/api-kbflow/v1"
    assert creds["api_key"] == "own-key"
