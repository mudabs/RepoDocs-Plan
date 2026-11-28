"""Per-model context windows and room for follow-up requests in a fitted context (#77 walkthrough feedback).

The server-wide window sized for a local 7B model starved a hosted model, and a context fitted to a small window left
no room for the files the model asked for next, so discovery ended "no-progress". Credential-free: every provider is
a local replay and the EventShare-shaped fixture from ``test_context_fit_eventshare`` stands in for the real source.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from repodocs.ai.budgets import RunLimits  # noqa: E402
from repodocs.web.app import WebSettings, create_app  # noqa: E402
from repodocs.web.jobs import JobSettings  # noqa: E402
from repodocs.web.security import AccessConfig  # noqa: E402
from repodocs.web.workspaces import WorkspaceSettings  # noqa: E402

from test_architecture_discovery import component  # noqa: E402
from test_context_fit_eventshare import _eventshare_shaped, _workspace  # noqa: E402
from test_web_jobs import ORIGIN, Api, Factory, Replay, request  # noqa: E402

KEY = "sk-test-0123456789abcdefghijklmnop"


class RecordingFactory(Factory):
    """Also records the limits each provider was built with."""

    def __init__(self, *providers: Replay) -> None:
        super().__init__(*providers)
        self.limits: list[RunLimits] = []

    def __call__(self, context: Any, limits: RunLimits) -> Replay:
        self.limits.append(limits)
        return super().__call__(context, limits)


def _app(tmp_path: Path, factory: Factory, windows: tuple[tuple[str, str, int], ...] = ()) -> Any:
    return create_app(
        WebSettings(AccessConfig(), WorkspaceSettings(tmp_path / "store", {"eventshare": _eventshare_shaped(tmp_path)}),
                    JobSettings(run_limits=RunLimits(context_window_tokens=32_768),
                                models=tuple((p, m) for p, m, _ in windows), model_windows=windows)),
        provider_factory=factory, ollama_models=lambda: None,
    )


def _openai(api: Api, model: str) -> str:
    response = api.post("/api/v1/providers", {"provider": "openai", "host": "https://api.openai.com/v1", "model": model, "api_key": KEY})
    assert response.status_code == 201, response.text
    return response.json()["provider_session_id"]


def _answer(message: dict[str, Any]) -> dict[str, Any]:
    first = message["excerpts"][0]
    return {"components": [component("Event service", "backend-service", [first["path"]], [first["id"]], repository="eventshare")],
            "connections": [], "alternatives": [], "requests": [], "complete": True}


def test_a_sized_model_uses_its_own_window_and_other_models_keep_the_server_window(tmp_path: Path) -> None:
    provider = Replay(_answer, name="openai", external=True)
    factory = RecordingFactory(provider)
    with TestClient(_app(tmp_path, factory, (("openai", "gpt-big", 128_000),)), base_url=ORIGIN) as client:
        api = Api(client)
        workspace = _workspace(api)
        small = api.preview(workspace, _openai(api, "gpt-unsized"))
        assert small["budget"]["limits"]["context_window_tokens"] == 32_768
        assert small["context_fit"]["fitted"] is True
        big_handle = _openai(api, "gpt-big")
        big = api.preview(workspace, big_handle)
        assert big["budget"]["limits"]["context_window_tokens"] == 128_000
        assert big["context_fit"]["fitted"] is False, "the 128k model gets the full context, not one fitted to 32k"
        assert big["context_fit"]["opened_files"] > small["context_fit"]["opened_files"]
        receipt = api.consent(workspace, big_handle, big["context_hash"]).json()["consent_receipt_id"]
        job = api.submit(request(workspace, provider=big_handle, context=big["context_hash"], receipt=receipt, max_requests=1)).json()
        done = api.wait(job["job_id"])
        offered = client.get("/api/v1/providers/models", headers={"Origin": ORIGIN}).json()["models"]
    assert (done["error"] or {}).get("code") != "stale-source", done
    assert len(provider.messages) == 1
    assert factory.limits[0].context_window_tokens == 128_000
    assert {"provider": "openai", "model": "gpt-big", "source": "operator", "context_window_tokens": 128_000} in offered


def test_a_fitted_context_keeps_room_for_the_files_the_model_asks_for(tmp_path: Path) -> None:
    """Regression: the first round used the whole fitted total, so every requested file was refused (no-progress)."""

    asked: list[str] = []

    def ask_for_more(message: dict[str, Any]) -> dict[str, Any]:
        shown = {item["path"] for item in message["excerpts"]}
        wanted = next(path for item in message["coverage"] for path in item["unopened_priority"] if path not in shown)
        asked.append(wanted)
        return {**_answer(message), "complete": False,
                "requests": [{"repository_id": "eventshare", "path": wanted, "line_start": 1, "line_end": 20}]}

    def finish(message: dict[str, Any]) -> dict[str, Any]:
        assert asked[0] in {item["path"] for item in message["excerpts"]}, "the requested file was not served"
        return _answer(message)

    provider = Replay(ask_for_more, finish)
    factory = Factory(provider)
    with TestClient(_app(tmp_path, factory), base_url=ORIGIN) as client:
        api = Api(client)
        workspace = _workspace(api)
        handle = api.provider()
        preview = api.preview(workspace, handle)
        assert preview["context_fit"]["fitted"] is True
        job = api.submit(request(workspace, provider=handle, context=preview["context_hash"], max_requests=3)).json()
        done = api.wait(job["job_id"])
    assert len(provider.messages) == 2, "the follow-up request was sent"
    assert done["state"] == "succeeded", done
