"""Application Manager service coordinating discovery, permissions, and adapters."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable, Optional

from agent.apps.adapter import (
    AdapterRegistry,
    AppActionResult,
    AppRuntimeStatus,
)
from agent.apps.discovery import DiscoveredApp, discover_all_applications
from agent.database.repositories import ApplicationRecord, ApplicationRepository


class ApplicationManagerError(Exception):
    """Structured error raised by ApplicationManager for API responses."""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class AppView:
    """Combined persistent metadata and live runtime status for an application."""

    record: ApplicationRecord
    runtime: AppRuntimeStatus


class ApplicationManager:
    """Manages discovered Windows applications, approvals, and safe launch/close."""

    def __init__(
        self,
        app_repo: ApplicationRepository,
        adapter_registry: Optional[AdapterRegistry] = None,
        discovery_fn: Optional[Callable[[], list[DiscoveredApp]]] = None,
    ) -> None:
        self.app_repo = app_repo
        self.adapters = adapter_registry or AdapterRegistry()
        self._discovery_fn = discovery_fn or discover_all_applications
        self._action_lock = threading.Lock()

    def refresh_inventory(self) -> list[AppView]:
        """Discover installed applications, sync to SQLite, and return current views."""
        discovered = self._discovery_fn()
        discovered_ids: set[str] = set()
        for item in discovered:
            discovered_ids.add(item.app_id)
            self.app_repo.upsert_discovered(
                app_id=item.app_id,
                adapter_type=item.adapter_type,
                display_name=item.display_name,
                executable_path=item.executable_path,
                launch_args=item.launch_args,
                source=item.source,
                publisher=item.publisher,
                version=item.version,
                is_available=item.is_available,
            )
        self.app_repo.mark_missing_unavailable(discovered_ids)
        self.app_repo.log_event(
            event_type="app.discovered",
            success=True,
            detail=f"Discovered {len(discovered)} applications",
        )
        return self.list_all_with_status()

    def list_all_with_status(self) -> list[AppView]:
        """Return all discovered applications with live running status (for Windows UI)."""
        records = self.app_repo.list_all()
        views: list[AppView] = []
        for rec in records:
            adapter = self.adapters.get(rec.adapter_type)
            runtime = adapter.is_running(rec)
            views.append(AppView(record=rec, runtime=runtime))
        return views

    def list_approved_with_status(self) -> list[AppView]:
        """Return only Windows-approved applications with live running status (for Android)."""
        records = self.app_repo.list_approved()
        views: list[AppView] = []
        for rec in records:
            adapter = self.adapters.get(rec.adapter_type)
            runtime = adapter.is_running(rec)
            views.append(AppView(record=rec, runtime=runtime))
        return views

    def set_approval(self, app_id: str, approved: bool) -> ApplicationRecord:
        rec = self.app_repo.set_approval(app_id, approved)
        if rec is None:
            raise ApplicationManagerError("APP_NOT_FOUND", f"Application '{app_id}' not found", 404)
        self.app_repo.log_event(
            event_type="app.approved" if approved else "app.revoked",
            success=True,
            app_id=rec.id,
            detail=f"{'Approved' if approved else 'Revoked'} remote launch for '{rec.display_name}'",
        )
        return rec

    def _require_approved_app(self, app_id: str) -> ApplicationRecord:
        if not app_id or len(app_id) > 64 or not app_id.replace("-", "").replace("_", "").isalnum():
            raise ApplicationManagerError("INVALID_APP_ID", "Invalid application ID", 400)
        rec = self.app_repo.get_by_id(app_id)
        if rec is None:
            raise ApplicationManagerError("APP_NOT_FOUND", f"Application '{app_id}' not found", 404)
        if not rec.is_approved:
            raise ApplicationManagerError(
                "APP_NOT_APPROVED",
                f"Application '{rec.display_name}' is not approved for remote control on Windows.",
                403,
            )
        return rec

    def get_status(self, app_id: str) -> AppView:
        rec = self._require_approved_app(app_id)
        adapter = self.adapters.get(rec.adapter_type)
        return AppView(record=rec, runtime=adapter.is_running(rec))

    def launch_app(self, app_id: str, device_id: Optional[str] = None) -> AppActionResult:
        with self._action_lock:
            rec = self._require_approved_app(app_id)
            adapter = self.adapters.get(rec.adapter_type)
            result = adapter.launch(rec)
            self.app_repo.log_event(
                event_type="app.launch",
                success=result.success,
                app_id=rec.id,
                device_id=device_id,
                detail=f"{result.status}: {result.message}",
            )
            return result

    def close_app(self, app_id: str, device_id: Optional[str] = None) -> AppActionResult:
        with self._action_lock:
            rec = self._require_approved_app(app_id)
            adapter = self.adapters.get(rec.adapter_type)
            result = adapter.close(rec)
            self.app_repo.log_event(
                event_type="app.close",
                success=result.success,
                app_id=rec.id,
                device_id=device_id,
                detail=f"{result.status}: {result.message}",
            )
            return result
