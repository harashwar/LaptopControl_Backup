"""Tests for Phase 7 File Manager security, operations, chunked transfers, and REST APIs."""

from __future__ import annotations

import base64
import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from agent.config import AgentConfig
from agent.connection.server import AgentRuntime, create_app
from agent.file_manager.file_access_policy import FileAccessPolicy, FileSecurityError


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _make_runtime(tmp_path: Path) -> AgentRuntime:
    return AgentRuntime.create(AgentConfig(db_path=tmp_path / "phase7_test.db"))


def _seed_device_and_session(runtime: AgentRuntime) -> tuple[str, str, Ed25519PrivateKey]:
    priv = Ed25519PrivateKey.generate()
    pub_b64 = _b64(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
    dev = runtime.device_repo.create_or_reactivate(
        device_name="Redmi-Phase7",
        device_model="23076RN4BI",
        public_key=pub_b64,
        key_fingerprint="fp-p7-1",
        credential_ref="cred-p7-1",
    )
    sess = runtime.session_repo.create(device_id=dev.id, remote_ip="192.168.1.90")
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
    return {
        "X-Device-Id": device_id,
        "X-Session-Id": session_id,
        "X-Timestamp": ts,
        "X-Signature": _b64(priv.sign(msg)),
    }


def test_file_access_policy_blocks_traversal_and_protected_dirs(tmp_path: Path) -> None:
    root = tmp_path / "approved"
    root.mkdir()
    (root / "notes.txt").write_text("hello", encoding="utf-8")

    # Traversal attempts must be rejected
    with pytest.raises(FileSecurityError):
        FileAccessPolicy.resolve_path(str(root), "../outside.txt", must_exist=False)
    with pytest.raises(FileSecurityError):
        FileAccessPolicy.resolve_path(str(root), "C:\\Windows\\System32", must_exist=False)
    with pytest.raises(FileSecurityError):
        FileAccessPolicy.resolve_path(str(root), "CON", must_exist=False)
    with pytest.raises(FileSecurityError):
        FileAccessPolicy.resolve_path(str(root), "", must_exist=True, allow_root=False)

    # Protected Windows system root must be rejected from approval
    win_dir = os.environ.get("WINDIR", r"C:\Windows")
    with pytest.raises(FileSecurityError):
        FileAccessPolicy.validate_new_root(win_dir)


def test_file_manager_rest_browse_ops_upload_download_and_revocation(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    dev_id, sess_id, priv = _seed_device_and_session(runtime)

    approved_dir = tmp_path / "shared_docs"
    approved_dir.mkdir()
    (approved_dir / "readme.txt").write_text("Phase 7 sample file", encoding="utf-8")

    root = runtime.file_service.add_approved_directory(str(approved_dir), label="SharedDocs")
    app = create_app(runtime)

    with TestClient(app) as client:
        # 1. List approved roots
        r_roots = client.get(
            "/api/v1/files/roots",
            headers=_signed_headers("GET", "/api/v1/files/roots", dev_id, sess_id, priv),
        )
        assert r_roots.status_code == 200
        assert len(r_roots.json()["roots"]) == 1
        assert "root_path" not in r_roots.json()["roots"][0]

        # 2. List directory
        r_list = client.get(
            f"/api/v1/files/list?root_id={root.dir_id}",
            headers=_signed_headers("GET", "/api/v1/files/list", dev_id, sess_id, priv),
        )
        assert r_list.status_code == 200
        assert [i["name"] for i in r_list.json()["items"]] == ["readme.txt"]

        # 3. Create folder, copy, rename, search, delete with confirmation
        r_mkdir = client.post(
            "/api/v1/files/folder",
            headers=_signed_headers("POST", "/api/v1/files/folder", dev_id, sess_id, priv),
            json={"root_id": root.dir_id, "parent_rel_path": "", "folder_name": "Work"},
        )
        assert r_mkdir.status_code == 200

        r_copy = client.post(
            "/api/v1/files/copy",
            headers=_signed_headers("POST", "/api/v1/files/copy", dev_id, sess_id, priv),
            json={
                "source_root_id": root.dir_id,
                "source_rel_path": "readme.txt",
                "dest_root_id": root.dir_id,
                "dest_parent_rel_path": "Work",
            },
        )
        assert r_copy.status_code == 200
        assert (approved_dir / "Work" / "readme.txt").exists()

        r_rename = client.post(
            "/api/v1/files/rename",
            headers=_signed_headers("POST", "/api/v1/files/rename", dev_id, sess_id, priv),
            json={"root_id": root.dir_id, "rel_path": "Work/readme.txt", "new_name": "guide.txt"},
        )
        assert r_rename.status_code == 200
        assert (approved_dir / "Work" / "guide.txt").exists()

        r_search = client.get(
            f"/api/v1/files/search?root_id={root.dir_id}&query=guide",
            headers=_signed_headers("GET", "/api/v1/files/search", dev_id, sess_id, priv),
        )
        assert r_search.status_code == 200
        assert len(r_search.json()["items"]) == 1

        # 4. Chunked upload with SHA-256 verification
        payload = b"ChunkedUploadContent-1234567890"
        sha = hashlib.sha256(payload).hexdigest()
        r_uinit = client.post(
            "/api/v1/files/upload/init",
            headers=_signed_headers("POST", "/api/v1/files/upload/init", dev_id, sess_id, priv),
            json={
                "root_id": root.dir_id,
                "parent_rel_path": "Work",
                "file_name": "uploaded.bin",
                "total_bytes": len(payload),
                "sha256": sha,
            },
        )
        assert r_uinit.status_code == 200
        tid = r_uinit.json()["transfer"]["transfer_id"]

        r_chunk1 = client.put(
            f"/api/v1/files/upload/{tid}/chunk?offset=0",
            headers=_signed_headers("PUT", f"/api/v1/files/upload/{tid}/chunk", dev_id, sess_id, priv),
            content=payload[:10],
        )
        assert r_chunk1.status_code == 200
        r_chunk2 = client.put(
            f"/api/v1/files/upload/{tid}/chunk?offset=10",
            headers=_signed_headers("PUT", f"/api/v1/files/upload/{tid}/chunk", dev_id, sess_id, priv),
            content=payload[10:],
        )
        assert r_chunk2.status_code == 200

        r_ucomp = client.post(
            f"/api/v1/files/upload/{tid}/complete",
            headers=_signed_headers("POST", f"/api/v1/files/upload/{tid}/complete", dev_id, sess_id, priv),
        )
        assert r_ucomp.status_code == 200
        assert r_ucomp.json()["transfer"]["status"] == "completed"
        assert (approved_dir / "Work" / "uploaded.bin").read_bytes() == payload

        # 5. Download init + Range stream
        r_dinit = client.post(
            "/api/v1/files/download/init",
            headers=_signed_headers("POST", "/api/v1/files/download/init", dev_id, sess_id, priv),
            json={"root_id": root.dir_id, "rel_path": "Work/uploaded.bin"},
        )
        assert r_dinit.status_code == 200
        dtid = r_dinit.json()["transfer"]["transfer_id"]
        d_headers = _signed_headers("GET", f"/api/v1/files/download/{dtid}", dev_id, sess_id, priv)
        d_headers["Range"] = "bytes=0-9"
        r_dl = client.get(f"/api/v1/files/download/{dtid}", headers=d_headers)
        assert r_dl.status_code == 206
        assert r_dl.content == payload[:10]

        # 6. Delete requires confirm=True
        r_del_no = client.post(
            "/api/v1/files/delete",
            headers=_signed_headers("POST", "/api/v1/files/delete", dev_id, sess_id, priv),
            json={"root_id": root.dir_id, "rel_path": "Work/uploaded.bin", "confirm": False},
        )
        assert r_del_no.status_code == 400

        r_del_yes = client.post(
            "/api/v1/files/delete",
            headers=_signed_headers("POST", "/api/v1/files/delete", dev_id, sess_id, priv),
            json={"root_id": root.dir_id, "rel_path": "Work/uploaded.bin", "confirm": True},
        )
        assert r_del_yes.status_code == 200
        assert not (approved_dir / "Work" / "uploaded.bin").exists()

        # 7. Revoking root blocks subsequent access
        assert runtime.file_service.remove_approved_directory(root.dir_id) is True
        r_after = client.get(
            f"/api/v1/files/list?root_id={root.dir_id}",
            headers=_signed_headers("GET", "/api/v1/files/list", dev_id, sess_id, priv),
        )
        assert r_after.status_code == 403
