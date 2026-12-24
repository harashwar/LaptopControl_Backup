"""Tests for Phase 2 application discovery, adapter lifecycle, permissions, and REST APIs."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from agent.apps.adapter import (
    AppActionResult,
    AppRuntimeStatus,
    GenericWindowsAppAdapter,
)
from agent.apps.discovery import (
    DiscoveredApp,
    compute_stable_app_id,
    deduplicate_apps,
    discover_start_menu_apps,
    infer_adapter_type,
)
from agent.apps.manager import ApplicationManager, ApplicationManagerError
from agent.config import AgentConfig
from agent.connection.server import AgentRuntime, create_app
from agent.database.repositories import ApplicationRecord


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _make_runtime(tmp_path: Path) -> AgentRuntime:
    cfg = AgentConfig(db_path=tmp_path / "phase2_test.db")
    return AgentRuntime.create(cfg)


def _seed_paired_device_and_session(runtime: AgentRuntime) -> tuple[str, str, Ed25519PrivateKey]:
    priv = Ed25519PrivateKey.generate()
    pub_b64 = _b64(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
    dev = runtime.device_repo.create_or_reactivate(
        device_name="Pixel-Test",
        device_model="Pixel 8",
        public_key=pub_b64,
        key_fingerprint="fp-test-1",
        credential_ref="cred-test-1",
    )
    sess = runtime.session_repo.create(device_id=dev.id, remote_ip="192.168.1.50")
    return dev.id, sess.id, priv


def _signed_headers(
    method: str,
    path: str,
    device_id: str,
    session_id: str,
    priv: Ed25519PrivateKey,
) -> dict[str, str]:
    ts = datetime.now(timezone.utc).isoformat()
    msg = f"{method}|{path}|{ts}|{session_id}".encode("utf-8")
    sig = _b64(priv.sign(msg))
    return {
        "X-Device-Id": device_id,
        "X-Session-Id": session_id,
        "X-Timestamp": ts,
        "X-Signature": sig,
    }


def test_discovery_stable_ids_and_deduplication(tmp_path: Path) -> None:
    fake_exe = tmp_path / "MyEditor.exe"
    fake_exe.write_bytes(b"MZ")
    lnk_dir = tmp_path / "StartMenu"
    lnk_dir.mkdir()
    lnk1 = lnk_dir / "My Editor.lnk"
    lnk1.write_bytes(b"lnk")

    def fake_resolver(paths: list[Path]) -> list[dict[str, str]]:
        return [{"lnk": str(p), "target": str(fake_exe), "args": ""} for p in paths]

    found = discover_start_menu_apps(start_menu_dirs=[lnk_dir], lnk_resolver=fake_resolver)
    assert len(found) == 1
    assert found[0].app_id == compute_stable_app_id(str(fake_exe))
    assert found[0].app_id == compute_stable_app_id(str(fake_exe))

    dup = DiscoveredApp(
        app_id=found[0].app_id,
        adapter_type="generic_windows",
        display_name="My Editor",
        executable_path=str(fake_exe),
        launch_args="[]",
        source="registry",
        publisher="Acme Corp",
        version="1.2.3",
    )
    deduped = deduplicate_apps([found[0], dup])
    assert len(deduped) == 1
    assert deduped[0].publisher == "Acme Corp"
    assert deduped[0].version == "1.2.3"


def test_adapter_type_hints() -> None:
    assert infer_adapter_type("Antigravity", r"C:\Apps\Antigravity.exe") == "antigravity"
    assert infer_adapter_type("Visual Studio Code", r"C:\VSCode\Code.exe") == "vscode"
    assert infer_adapter_type("Windows Terminal", r"C:\WindowsApps\wt.exe") == "terminal"
    assert infer_adapter_type("Google Chrome", r"C:\Chrome\chrome.exe") == "browser"
    assert infer_adapter_type("Custom Tool", r"C:\Tools\tool.exe") == "generic_windows"


def test_manager_permission_and_invalid_id_checks(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    fake_exe = tmp_path / "NoteApp.exe"
    fake_exe.write_bytes(b"MZ")
    app_id = compute_stable_app_id(str(fake_exe))

    mgr = ApplicationManager(
        app_repo=runtime.app_repo,
        discovery_fn=lambda: [
            DiscoveredApp(
                app_id=app_id,
                adapter_type="generic_windows",
                display_name="NoteApp",
                executable_path=str(fake_exe),
                launch_args="[]",
                source="known_app",
            )
        ],
    )
    mgr.refresh_inventory()

    # Unapproved app must be rejected
    assert mgr.list_approved_with_status() == []
    try:
        mgr.launch_app(app_id)
        assert False, "Expected ApplicationManagerError for unapproved app"
    except ApplicationManagerError as exc:
        assert exc.code == "APP_NOT_APPROVED"
        assert exc.status_code == 403

    # Invalid ID must be rejected
    try:
        mgr.launch_app("../bad")
        assert False, "Expected ApplicationManagerError for invalid ID"
    except ApplicationManagerError as exc:
        assert exc.code == "INVALID_APP_ID"
        assert exc.status_code == 400


def test_generic_adapter_unavailable_and_protected_exe(tmp_path: Path) -> None:
    adapter = GenericWindowsAppAdapter()
    missing = ApplicationRecord(
        id="abc123",
        adapter_type="generic_windows",
        display_name="MissingApp",
        executable_path=str(tmp_path / "does_not_exist.exe"),
        launch_args="[]",
        source="known_app",
        publisher=None,
        version=None,
        is_approved=True,
        is_available=True,
        last_discovered_at="",
        updated_at="",
    )
    res_missing = adapter.launch(missing)
    assert res_missing.success is False
    assert res_missing.status == "unavailable"

    sys_exe = Path(r"C:\Windows\System32\svchost.exe")
    if sys_exe.is_file():
        protected = ApplicationRecord(
            id="sys123",
            adapter_type="generic_windows",
            display_name="svchost",
            executable_path=str(sys_exe),
            launch_args="[]",
            source="known_app",
            publisher=None,
            version=None,
            is_approved=True,
            is_available=True,
            last_discovered_at="",
            updated_at="",
        )
        res_prot = adapter.launch(protected)
        assert res_prot.success is False
        assert res_prot.status == "protected"
        res_close_prot = adapter.close(protected)
        assert res_close_prot.success is False
        assert res_close_prot.status == "protected"


def test_rest_apps_api_auth_launch_status_and_close(tmp_path: Path, monkeypatch) -> None:
    runtime = _make_runtime(tmp_path)
    device_id, session_id, priv = _seed_paired_device_and_session(runtime)

    fake_exe = tmp_path / "DemoApp.exe"
    fake_exe.write_bytes(b"MZ")
    app_id = compute_stable_app_id(str(fake_exe))

    runtime.app_repo.upsert_discovered(
        app_id=app_id,
        adapter_type="generic_windows",
        display_name="DemoApp",
        executable_path=str(fake_exe),
        launch_args="[]",
        source="known_app",
        publisher="Demo",
        version="1.0",
        is_available=True,
    )
    runtime.app_manager.set_approval(app_id, True)

    state = {"running": False}
    adapter = runtime.app_manager.adapters.get("generic_windows")
    monkeypatch.setattr(
        adapter,
        "is_running",
        lambda _app: AppRuntimeStatus(running=state["running"], process_count=1 if state["running"] else 0, available=True),
    )

    def fake_launch(_app: ApplicationRecord) -> AppActionResult:
        state["running"] = True
        return AppActionResult(success=True, status="launched", message="Launched 'DemoApp'.", running=True)

    def fake_close(_app: ApplicationRecord) -> AppActionResult:
        state["running"] = False
        return AppActionResult(success=True, status="closed", message="'DemoApp' closed gracefully.", running=False)

    monkeypatch.setattr(adapter, "launch", fake_launch)
    monkeypatch.setattr(adapter, "close", fake_close)

    client = TestClient(create_app(runtime))

    # Unauthenticated request must fail
    unauth = client.get("/api/v1/apps")
    assert unauth.status_code == 401

    # Authenticated list
    resp_list = client.get(
        "/api/v1/apps",
        headers=_signed_headers("GET", "/api/v1/apps", device_id, session_id, priv),
    )
    assert resp_list.status_code == 200
    apps = resp_list.json()["apps"]
    assert len(apps) == 1
    assert apps[0]["id"] == app_id
    assert apps[0]["running"] is False

    # Authenticated launch
    launch_path = f"/api/v1/apps/{app_id}/launch"
    resp_launch = client.post(
        launch_path,
        headers=_signed_headers("POST", launch_path, device_id, session_id, priv),
    )
    assert resp_launch.status_code == 200
    assert resp_launch.json()["success"] is True
    assert resp_launch.json()["running"] is True

    # Status reflects running
    status_path = f"/api/v1/apps/{app_id}/status"
    resp_status = client.get(
        status_path,
        headers=_signed_headers("GET", status_path, device_id, session_id, priv),
    )
    assert resp_status.status_code == 200
    assert resp_status.json()["app"]["running"] is True

    # Authenticated close
    close_path = f"/api/v1/apps/{app_id}/close"
    resp_close = client.post(
        close_path,
        headers=_signed_headers("POST", close_path, device_id, session_id, priv),
    )
    assert resp_close.status_code == 200
    assert resp_close.json()["success"] is True
    assert resp_close.json()["running"] is False

    # Revoked device must be rejected
    runtime.pairing_service.revoke_device(device_id)
    resp_revoked = client.get(
        "/api/v1/apps",
        headers=_signed_headers("GET", "/api/v1/apps", device_id, session_id, priv),
    )
    assert resp_revoked.status_code == 403
