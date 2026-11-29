"""Explicit pinned-application/SDK/loopback integration; provider always scripted."""

import os
import threading
import time
from pathlib import Path

import httpx
import pytest

if os.environ.get("STUDY_V1_APPLICATION_TESTS") != "1":
    pytest.skip(
        "Explicit pinned application integration is not enabled",
        allow_module_level=True,
    )

pytest.importorskip("openai")
salesagent = pytest.importorskip("salesagent")
uvicorn = pytest.importorskip("uvicorn")

from test_canary_controller import (
    local_sockets_only,  # noqa: F401 - reuse literal-loopback fixture
)
from test_canary_sdk import ScriptedProvider
from test_study_live_control import manifest, readiness
from test_study_live_integration import (
    recipe,  # noqa: F401 - shared opt-in launcher fixture
)

from harness.study import live_control as live


@pytest.mark.parametrize("failure", [False, True])
def test_genuine_application_sdk_canary_and_shutdown(tmp_path, request, failure):
    launcher = request.getfixturevalue("recipe")
    request.getfixturevalue("local_sockets_only")
    app_root = Path(salesagent.__file__).resolve().parents[2]
    m = manifest()
    m = live.decode(
        live.ExecutionManifest,
        {
            **m.model_dump(mode="json"),
            "source": {
                **m.source.model_dump(mode="json"),
                "application_root": str(app_root),
            },
        },
    )
    admission = live.Admission.initialize(tmp_path / "artifacts", m)
    operation = admission.begin("canary_target", "SYNTHETIC-app", readiness(m))
    script = ScriptedProvider()
    outbound = []

    def provider(request):
        outbound.append(request)
        if failure:
            return httpx.Response(500, json={"error": {"code": "server_error"}})
        return script(request)

    app, sdk, listener = launcher.serve_application(
        admission,
        operation,
        [t.message for t in live.selection_v3.TURNS],
        "offline-canary-placeholder",
        httpx.MockTransport(provider),
    )
    server = uvicorn.Server(
        uvicorn.Config(app, log_config=None, access_log=False, log_level="critical")
    )
    thread = threading.Thread(
        target=server.run, kwargs={"sockets": [listener]}, daemon=True
    )
    try:
        thread.start()
        deadline = time.monotonic() + 10
        while not server.started:
            assert thread.is_alive() and time.monotonic() < deadline
            time.sleep(0.01)
        saved = {}

        def execute():
            return live.run_target_canary(
                admission,
                operation,
                httpx.HTTPTransport(retries=0),
                f"http://127.0.0.1:{listener.getsockname()[1]}",
                lambda name, value: saved.update({name: value}),
            )

        if failure:
            with pytest.raises(live.LiveControlError):
                execute()
            assert len(outbound) == 1
            assert admission.inspect()["unresolved_attempts"] == 1
            return
        result = execute()
        assert result["slots"] == ["A1", "B1", "A2", "B2"]
        assert result["mechanical"] in {"PASS", "FAIL"}
        assert len(script.requests) == 12
        assert admission.inspect()["provider_attempts"] == 12
        assert len([n for n in saved if n.startswith("assessment-")]) == 4
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sdk.close()
        listener.close()
        assert not thread.is_alive()
