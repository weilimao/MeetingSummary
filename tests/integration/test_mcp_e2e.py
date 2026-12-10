"""Integration tests for FastAPI /mcp HTTP endpoint, /api/config/mcp, and stdio transport."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from typing import AsyncIterator, Callable

from fastapi.testclient import TestClient
import pytest
import yaml

from src.adapters.sqlite_repo import SqliteStorageRepo
from src.api.container import AppContainer
from src.api.server import create_app
from src.core.speech_gate import SileroSpeechGate
from src.shared.config import (
    ASRConfig,
    AppConfig,
    AudioConfig,
    LLMConfig,
    LLMProfileConfig,
    McpConfig,
    SpeakerConfig,
    StorageConfig,
)
from src.shared.models import AudioChannel, AudioChunk, MeetingSession, MeetingStatus, MeetingSummary, TranscriptTurn


class _DummyAudioSource:
    def start(self, on_chunk: Callable[[AudioChunk], None]) -> None:
        return None

    def stop(self) -> None:
        return None


class _DummyASR:
    def transcribe(self, samples, sample_rate: int) -> str:
        return ""


class _DummyEmbedding:
    def extract_embedding(self, samples, sample_rate: int):
        return None


class _MockLLM:
    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def model_name(self) -> str:
        return "mock-gpt"

    async def complete(self, system_prompt: str, user_prompt: str) -> str:
        if "增量" in system_prompt or "本时段" in user_prompt:
            return "- 增量要点：完成 MCP 接口对接。"
        return "## 1. 总结\n- 完成 MCP 全流程验证。"

    async def stream_complete(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
        yield "ok"


def _build_test_config(tmp_path: Path, auth_token: str = "") -> AppConfig:
    return AppConfig(
        mcp=McpConfig(enabled=True, endpoint_path="/mcp", auth_token=auth_token),
        storage=StorageConfig(
            db_path=str(tmp_path / "meetings.db"),
            export_dir=str(tmp_path / "exports"),
        ),
        audio=AudioConfig(),
        asr=ASRConfig(enable_speech_gate=False),
        speaker=SpeakerConfig(enabled=False),
        llm=LLMConfig(
            active_profile="openai_default",
            profiles={
                "openai_default": LLMProfileConfig(
                    provider="openai",
                    base_url="https://api.openai.com/v1",
                    api_key="test-key",
                    model="mock-gpt",
                )
            },
        ),
    )


def _seed_db(repo: SqliteStorageRepo) -> None:
    repo.create_meeting(
        MeetingSession(
            meeting_id="mtg_e2e",
            title="MCP 联调测试会",
            status=MeetingStatus.ENDED,
            started_at="2026-12-09T11:00:00Z",
            ended_at="2026-12-09T11:30:00Z",
        )
    )
    repo.save_turn(
        TranscriptTurn(
            turn_id="turn_e2e_1",
            meeting_id="mtg_e2e",
            channel=AudioChannel.LOCAL_MIC,
            speaker_id="spk_a",
            speaker_name="王工",
            speaker_role="架构师",
            text="今天把 MCP 接入验证通过。",
            start_ms=1000,
            end_ms=3000,
        )
    )
    repo.save_summary(
        MeetingSummary(
            meeting_id="mtg_e2e",
            is_incremental=True,
            content_markdown="### [00:00:01] 实时增量纪要\n- 验证 MCP 接口。",
            model_used="mock-gpt",
            provider_used="openai",
            turn_count_covered=1,
            created_at="2026-12-09T11:10:00Z",
        ),
        covered_turn_ids=["turn_e2e_1"],
    )


def test_http_mcp_endpoint_and_config_info(tmp_path: Path) -> None:
    cfg = _build_test_config(tmp_path)
    container = AppContainer.create(
        config=cfg,
        config_path=tmp_path / "config.yaml",
        audio_source=_DummyAudioSource(),
        asr_engine=_DummyASR(),
        embedding_engine=_DummyEmbedding(),
        llm_provider=_MockLLM(),
        speech_gate=SileroSpeechGate("missing.onnx", enabled=False),
    )
    _seed_db(container.repo)
    app = create_app(container=container)

    with TestClient(app) as client:
        # 1. Config endpoint exposes live URL, python path, and tool specs
        cfg_resp = client.get("/api/config/mcp")
        assert cfg_resp.status_code == 200
        info = cfg_resp.json()
        assert info["enabled"] is True
        assert info["http_url"].endswith("/mcp")
        assert info["stdio_args"] == ["-m", "src.mcp_stdio"]
        tool_names = {t["name"] for t in info["tools"]}
        assert {"list_meetings", "get_meeting_summary", "generate_meeting_summary"} <= tool_names

        # 2. Initialize + notification + tools/call over HTTP
        init_r = client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        )
        assert init_r.status_code == 200
        assert init_r.json()["result"]["serverInfo"]["name"] == "ai-meeting-summary"

        notif_r = client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        )
        assert notif_r.status_code == 202

        # Read incremental summary
        inc_r = client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "get_meeting_summary",
                    "arguments": {"meeting_id": "mtg_e2e", "summary_type": "incremental"},
                },
            },
        )
        assert inc_r.status_code == 200
        assert "验证 MCP 接口" in inc_r.json()["result"]["content"][0]["text"]

        # Trigger final summary generation and verify retrieval
        gen_r = client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "generate_meeting_summary",
                    "arguments": {"meeting_id": "mtg_e2e", "summary_type": "final", "detail_level": "compact"},
                },
            },
        )
        assert gen_r.status_code == 200
        assert gen_r.json()["result"]["structuredContent"]["summary_type"] == "final"
        assert "完成 MCP 全流程验证" in gen_r.json()["result"]["content"][0]["text"]

        # GET /mcp info & SSE 405 behavior
        info_r = client.get("/mcp")
        assert info_r.status_code == 200
        assert info_r.json()["name"] == "ai-meeting-summary"
        assert info_r.json()["transport"] == "streamable-http"

        sse_probe = client.get("/mcp", headers={"Accept": "text/event-stream"})
        assert sse_probe.status_code == 405


def test_http_mcp_bearer_auth_guard(tmp_path: Path) -> None:
    cfg = _build_test_config(tmp_path, auth_token="secret-mcp-token")
    container = AppContainer.create(
        config=cfg,
        config_path=tmp_path / "config.yaml",
        audio_source=_DummyAudioSource(),
        asr_engine=_DummyASR(),
        embedding_engine=_DummyEmbedding(),
        llm_provider=_MockLLM(),
        speech_gate=SileroSpeechGate("missing.onnx", enabled=False),
    )
    app = create_app(container=container)

    with TestClient(app) as client:
        unauth = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
        assert unauth.status_code == 401

        auth_ok = client.post(
            "/mcp",
            headers={"Authorization": "Bearer secret-mcp-token"},
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        )
        assert auth_ok.status_code == 200
        assert auth_ok.json()["result"] == {}


def test_stdio_mcp_process_roundtrip(tmp_path: Path) -> None:
    db_path = tmp_path / "stdio_meetings.db"
    export_dir = tmp_path / "stdio_exports"
    cfg_path = tmp_path / "stdio_config.yaml"

    repo = SqliteStorageRepo(db_path)
    repo.initialize()
    try:
        _seed_db(repo)
    finally:
        repo.close()

    cfg_payload = {
        "storage": {"db_path": str(db_path), "export_dir": str(export_dir)},
        "speaker": {"enabled": False},
        "asr": {"enable_speech_gate": False},
    }
    cfg_path.write_text(yaml.safe_dump(cfg_payload, allow_unicode=True), encoding="utf-8")

    env = os.environ.copy()
    env["TXHY_CONFIG_PATH"] = str(cfg_path)
    env["PYTHONIOENCODING"] = "utf-8"
    project_root = Path(__file__).resolve().parents[2]

    requests = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "get_meeting_summary",
                        "arguments": {"meeting_id": "mtg_e2e", "summary_type": "incremental"},
                    },
                },
                ensure_ascii=False,
            ),
        ]
    ) + "\n"

    proc = subprocess.run(
        [sys.executable, "-m", "src.mcp_stdio"],
        input=requests,
        text=True,
        encoding="utf-8",
        capture_output=True,
        cwd=str(project_root),
        env=env,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    lines = [json.loads(line) for line in proc.stdout.strip().splitlines() if line.strip()]
    assert len(lines) == 2
    assert lines[0]["result"]["serverInfo"]["name"] == "ai-meeting-summary"
    assert "验证 MCP 接口" in lines[1]["result"]["content"][0]["text"]
