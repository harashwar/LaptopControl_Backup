"""PySide6 visible desktop interface for the LaptopControl Windows agent."""

from __future__ import annotations

import socket
import threading
from typing import Optional

import uvicorn
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from agent.connection.server import AgentRuntime, create_app
from agent.discovery.mdns import MdnsAdvertiser, get_local_lan_ip
from agent.logging_setup import get_logger
from agent.ui.qr_dialog import QrPairingDialog

logger = get_logger("ui.main_window")


class MainWindow(QMainWindow):
    """Main desktop control window for the Windows agent."""

    def __init__(self, runtime: AgentRuntime) -> None:
        super().__init__()
        self.runtime = runtime
        self._server: Optional[uvicorn.Server] = None
        self._server_thread: Optional[threading.Thread] = None
        self._mdns: Optional[MdnsAdvertiser] = None
        self._prompted_pairings: set[str] = set()
        self._prompted_streams: set[str] = set()
        self._prompted_controls: set[str] = set()
        self._prompted_keyboards: set[str] = set()
        self._prompted_commands: set[str] = set()
        self._prompted_ag_tasks: set[str] = set()
        self._prompted_recordings: set[str] = set()

        self.setWindowTitle("LaptopControl Agent")
        self.resize(940, 700)
        self.setStyleSheet(
            """
            QMainWindow, QWidget { background-color: #0B0F17; color: #E2E8F0; font-family: 'Segoe UI'; }
            QPushButton { background-color: #1E293B; color: #F8FAFC; border: 1px solid #334155; padding: 8px 14px; border-radius: 6px; font-weight: 500; }
            QPushButton:hover { background-color: #334155; }
            QPushButton:disabled { color: #64748B; background-color: #111827; }
            QTableWidget { background-color: #111827; border: 1px solid #1F2937; gridline-color: #1F2937; }
            QHeaderView::section { background-color: #1E293B; color: #CBD5E1; padding: 6px; border: none; }
            QTabWidget::pane { border: 1px solid #1F2937; }
            QTabBar::tab { background-color: #111827; color: #94A3B8; padding: 8px 16px; border: 1px solid #1F2937; }
            QTabBar::tab:selected { background-color: #1E293B; color: #F8FAFC; font-weight: 600; }
            """
        )

        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)

        root = QWidget()
        self.tabs.addTab(root, "Dashboard & Controls")
        layout = QVBoxLayout(root)
        layout.setSpacing(14)
        layout.setContentsMargins(18, 18, 18, 18)

        # Header + Controls
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("LaptopControl Windows Agent")
        title.setStyleSheet("font-size: 20px; font-weight: 700; color: #F8FAFC;")
        self.status_label = QLabel("Status: Stopped")
        self.status_label.setStyleSheet("font-size: 13px; color: #F87171;")
        title_box.addWidget(title)
        title_box.addWidget(self.status_label)
        header.addLayout(title_box)
        header.addStretch()

        self.start_btn = QPushButton("Start Agent")
        self.start_btn.setStyleSheet("background-color: #0284C7; border-color: #0369A1;")
        self.start_btn.clicked.connect(self.start_agent)

        self.stop_btn = QPushButton("Stop Agent")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_agent)

        self.pair_btn = QPushButton("Pair Device (QR)")
        self.pair_btn.setEnabled(False)
        self.pair_btn.clicked.connect(self.show_qr_pairing)

        header.addWidget(self.start_btn)
        header.addWidget(self.stop_btn)
        header.addWidget(self.pair_btn)
        layout.addLayout(header)

        # Info bar
        info_frame = QFrame()
        info_frame.setStyleSheet("background-color: #111827; border: 1px solid #1F2937; border-radius: 8px; padding: 8px;")
        info_layout = QHBoxLayout(info_frame)
        self.network_label = QLabel(f"LAN: {get_local_lan_ip()}:{self.runtime.config.port}")
        self.sessions_label = QLabel("Active Sessions: 0")
        self.agent_id_label = QLabel(f"Agent ID: {self.runtime.agent_id[:8]}...")
        for lbl in (self.network_label, self.sessions_label, self.agent_id_label):
            lbl.setStyleSheet("color: #94A3B8; font-size: 12px; border: none;")
            info_layout.addWidget(lbl)
        layout.addWidget(info_frame)

        # Remote Desktop / Screen Sharing Status Bar
        stream_frame = QFrame()
        stream_frame.setStyleSheet("background-color: #111827; border: 1px solid #1F2937; border-radius: 8px; padding: 8px;")
        stream_layout = QHBoxLayout(stream_frame)
        self.stream_status_label = QLabel("Screen Sharing: Idle")
        self.stream_status_label.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 600; border: none;")
        self.stream_device_label = QLabel("Viewer: None")
        self.stream_metrics_label = QLabel("Resolution: - | FPS: -")
        for lbl in (self.stream_device_label, self.stream_metrics_label):
            lbl.setStyleSheet("color: #94A3B8; font-size: 12px; border: none;")
        self.stop_stream_btn = QPushButton("Stop Sharing")
        self.stop_stream_btn.setEnabled(False)
        self.stop_stream_btn.setStyleSheet("background-color: #7F1D1D; border-color: #991B1B;")
        self.stop_stream_btn.clicked.connect(self._stop_active_stream)
        stream_layout.addWidget(self.stream_status_label)
        stream_layout.addWidget(self.stream_device_label)
        stream_layout.addWidget(self.stream_metrics_label)
        stream_layout.addStretch()
        stream_layout.addWidget(self.stop_stream_btn)
        layout.addWidget(stream_frame)

        # Remote Control Status Bar (Phase 3B)
        control_frame = QFrame()
        control_frame.setStyleSheet("background-color: #111827; border: 1px solid #1F2937; border-radius: 8px; padding: 8px;")
        control_layout = QHBoxLayout(control_frame)
        self.control_status_label = QLabel("Remote Control: Idle")
        self.control_status_label.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 600; border: none;")
        self.control_device_label = QLabel("Controller: None")
        self.control_device_label.setStyleSheet("color: #94A3B8; font-size: 12px; border: none;")
        self.stop_control_btn = QPushButton("Stop Remote Control")
        self.stop_control_btn.setEnabled(False)
        self.stop_control_btn.setStyleSheet("background-color: #991B1B; border-color: #B91C1C;")
        self.stop_control_btn.clicked.connect(self._stop_active_control)
        control_layout.addWidget(self.control_status_label)
        control_layout.addWidget(self.control_device_label)
        control_layout.addStretch()
        control_layout.addWidget(self.stop_control_btn)
        layout.addWidget(control_frame)

        # Remote Keyboard Control Status Bar (Phase 3C)
        kb_frame = QFrame()
        kb_frame.setStyleSheet("background-color: #111827; border: 1px solid #1F2937; border-radius: 8px; padding: 8px;")
        kb_layout = QHBoxLayout(kb_frame)
        self.kb_status_label = QLabel("Keyboard Control: Idle")
        self.kb_status_label.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 600; border: none;")
        self.kb_device_label = QLabel("Controller: None")
        self.kb_device_label.setStyleSheet("color: #94A3B8; font-size: 12px; border: none;")
        self.stop_kb_btn = QPushButton("Stop Keyboard Control")
        self.stop_kb_btn.setEnabled(False)
        self.stop_kb_btn.setStyleSheet("background-color: #991B1B; border-color: #B91C1C;")
        self.stop_kb_btn.clicked.connect(self._stop_active_keyboard)
        kb_layout.addWidget(self.kb_status_label)
        kb_layout.addWidget(self.kb_device_label)
        kb_layout.addStretch()
        kb_layout.addWidget(self.stop_kb_btn)
        layout.addWidget(kb_frame)

        # Paired Devices Table
        devices_title = QLabel("Paired Android Devices")
        devices_title.setStyleSheet("font-size: 14px; font-weight: 600;")
        layout.addWidget(devices_title)

        self.devices_table = QTableWidget(0, 5)
        self.devices_table.setHorizontalHeaderLabels(["Device", "Model", "Status", "Last Seen", "Action"])
        self.devices_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.devices_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.devices_table)

        # Application Manager Table
        apps_header = QHBoxLayout()
        apps_title = QLabel("Application Manager (Remote Launch Approval)")
        apps_title.setStyleSheet("font-size: 14px; font-weight: 600;")
        self.refresh_apps_btn = QPushButton("Refresh Apps")
        self.refresh_apps_btn.clicked.connect(self._refresh_apps_inventory)
        apps_header.addWidget(apps_title)
        apps_header.addStretch()
        apps_header.addWidget(self.refresh_apps_btn)
        layout.addLayout(apps_header)

        self.apps_table = QTableWidget(0, 5)
        self.apps_table.setHorizontalHeaderLabels(["Application", "Source", "Adapter", "Status", "Remote Launch"])
        self.apps_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.apps_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.apps_table)

        # Recent Events Table
        events_title = QLabel("Recent Connection Events")
        events_title.setStyleSheet("font-size: 14px; font-weight: 600;")
        layout.addWidget(events_title)

        self.events_table = QTableWidget(0, 4)
        self.events_table.setHorizontalHeaderLabels(["Time (UTC)", "Event", "Result", "Detail"])
        self.events_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.events_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.events_table)

        self._build_terminal_tab()
        self._build_antigravity_tab()
        self._build_media_tab()
        self._build_files_and_system_tab()

        # Periodic UI refresh timer (checks pending pairing confirmations & refreshes tables)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_ui)
        self._refresh_timer.start(1500)
        if not self.runtime.app_repo.list_all():
            self._refresh_apps_inventory()
        self._refresh_ui()

    def start_agent(self) -> None:
        if self._server_thread is not None and self._server_thread.is_alive():
            return
        app = create_app(self.runtime)
        cfg = uvicorn.Config(
            app,
            host=self.runtime.config.host,
            port=self.runtime.config.port,
            log_level="warning",
        )
        self._server = uvicorn.Server(cfg)
        self._server_thread = threading.Thread(target=self._server.run, daemon=True)
        self._server_thread.start()

        self._mdns = MdnsAdvertiser(
            agent_id=self.runtime.agent_id,
            agent_name=socket.gethostname() or "Windows-PC",
            port=self.runtime.config.port,
            protocol_version=self.runtime.config.protocol_version,
        )
        try:
            self._mdns.start()
        except Exception as exc:
            logger.warning("mDNS start failed: %s", exc)

        self.status_label.setText(f"Status: Running on {get_local_lan_ip()}:{self.runtime.config.port}")
        self.status_label.setStyleSheet("font-size: 13px; color: #34D399;")
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.pair_btn.setEnabled(True)

    def stop_agent(self) -> None:
        self.runtime.input_manager.stop_all(reason="Agent stopped from Windows")
        self.runtime.stream_manager.stop_all(reason="Agent stopped from Windows")
        try:
            self.runtime.terminal_manager.run_threadsafe(self.runtime.terminal_manager.stop_all())
        except Exception:
            pass
        self.runtime.antigravity_manager.stop_automation()
        self.runtime.media_service.stop_all()
        if self._mdns is not None:
            self._mdns.stop()
            self._mdns = None
        if self._server is not None:
            self._server.should_exit = True
            self._server = None
        self.status_label.setText("Status: Stopped")
        self.status_label.setStyleSheet("font-size: 13px; color: #F87171;")
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.pair_btn.setEnabled(False)

    def show_qr_pairing(self) -> None:
        bundle = self.runtime.pairing_service.create_pairing_challenge()
        dialog = QrPairingDialog(bundle, self)
        dialog.exec()

    def _refresh_ui(self) -> None:
        self.sessions_label.setText(
            f"Active Sessions: {self.runtime.ws_manager.active_session_count()}"
        )
        self._check_pending_pairings()
        self._check_pending_streams()
        self._check_pending_controls()
        self._check_pending_keyboards()
        self._check_pending_terminal_commands()
        self._check_pending_antigravity_tasks()
        self._check_pending_recordings()
        self._reload_stream_status()
        self._reload_control_status()
        self._reload_keyboard_status()
        self._reload_devices()
        self._reload_apps()
        self._reload_events()
        self._reload_terminal_ui()
        self._reload_antigravity_ui()
        self._reload_media_ui()
        self._reload_files_and_system_ui()

    def _check_pending_streams(self) -> None:
        pending = self.runtime.stream_manager.list_pending_approvals()
        for req in pending:
            if req.stream_id in self._prompted_streams:
                continue
            self._prompted_streams.add(req.stream_id)
            reply = QMessageBox.question(
                self,
                "Confirm Screen Sharing",
                f"Allow Android device '{req.device_name}' to view your Windows desktop screen live?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            try:
                if reply == QMessageBox.StandardButton.Yes:
                    self.runtime.stream_manager.approve_stream(req.stream_id)
                else:
                    self.runtime.stream_manager.reject_stream(req.stream_id)
            except Exception as exc:
                QMessageBox.warning(self, "Screen Sharing Error", str(exc))

    def _reload_stream_status(self) -> None:
        sess = self.runtime.stream_manager.active_stream()
        if sess is None:
            self.stream_status_label.setText("Screen Sharing: Idle")
            self.stream_status_label.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 600; border: none;")
            self.stream_device_label.setText("Viewer: None")
            self.stream_metrics_label.setText("Resolution: - | FPS: -")
            self.stop_stream_btn.setEnabled(False)
        else:
            self.stream_status_label.setText(f"Screen Sharing: {sess.status.upper()}")
            self.stream_status_label.setStyleSheet("color: #34D399; font-size: 12px; font-weight: 700; border: none;")
            self.stream_device_label.setText(f"Viewer: {sess.device_name}")
            self.stream_metrics_label.setText(f"Resolution: {sess.resolution} | FPS: {sess.fps:.1f}")
            self.stop_stream_btn.setEnabled(True)

    def _stop_active_stream(self) -> None:
        self.runtime.stream_manager.stop_all(reason="Stopped by Windows user")
        self._reload_stream_status()

    def _check_pending_controls(self) -> None:
        pending = self.runtime.input_manager.list_pending_approvals()
        for req in pending:
            if req.control_id in self._prompted_controls:
                continue
            self._prompted_controls.add(req.control_id)
            reply = QMessageBox.question(
                self,
                "Confirm Remote Mouse Control",
                f"Allow Android device '{req.device_name}' to control your Windows mouse cursor?\n(Keyboard input is disabled.)",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            try:
                if reply == QMessageBox.StandardButton.Yes:
                    self.runtime.input_manager.approve_control(req.control_id)
                else:
                    self.runtime.input_manager.reject_control(req.control_id)
            except Exception as exc:
                QMessageBox.warning(self, "Remote Control Error", str(exc))

    def _reload_control_status(self) -> None:
        sess = self.runtime.input_manager.active_control()
        if sess is None:
            self.control_status_label.setText("Remote Control: Idle")
            self.control_status_label.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 600; border: none;")
            self.control_device_label.setText("Controller: None")
            self.stop_control_btn.setEnabled(False)
        else:
            self.control_status_label.setText(f"REMOTE CONTROL ACTIVE ({sess.status.upper()})")
            self.control_status_label.setStyleSheet("color: #FBBF24; font-size: 12px; font-weight: 700; border: none;")
            self.control_device_label.setText(f"Controller: {sess.device_name}")
            self.stop_control_btn.setEnabled(True)

    def _stop_active_control(self) -> None:
        self.runtime.input_manager.stop_all(reason="Stopped by Windows user")
        self._reload_control_status()
        self._reload_keyboard_status()

    def _check_pending_keyboards(self) -> None:
        pending = self.runtime.input_manager.list_pending_keyboard_approvals()
        for req in pending:
            if req.control_id in self._prompted_keyboards:
                continue
            self._prompted_keyboards.add(req.control_id)
            reply = QMessageBox.question(
                self,
                "Confirm Remote Keyboard Control",
                f"Allow Android device '{req.device_name}' to send remote keyboard input to this laptop?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            try:
                if reply == QMessageBox.StandardButton.Yes:
                    self.runtime.input_manager.approve_keyboard(req.control_id)
                else:
                    self.runtime.input_manager.reject_keyboard(req.control_id)
            except Exception as exc:
                QMessageBox.warning(self, "Keyboard Control Error", str(exc))

    def _reload_keyboard_status(self) -> None:
        sess = self.runtime.input_manager.active_keyboard()
        if sess is None:
            self.kb_status_label.setText("Keyboard Control: Idle")
            self.kb_status_label.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 600; border: none;")
            self.kb_device_label.setText("Controller: None")
            self.stop_kb_btn.setEnabled(False)
        else:
            self.kb_status_label.setText(f"KEYBOARD CONTROL ACTIVE ({sess.status.upper()})")
            self.kb_status_label.setStyleSheet("color: #38BDF8; font-size: 12px; font-weight: 700; border: none;")
            self.kb_device_label.setText(f"Controller: {sess.device_name}")
            self.stop_kb_btn.setEnabled(True)

    def _stop_active_keyboard(self) -> None:
        sess = self.runtime.input_manager.active_keyboard()
        if sess is not None:
            self.runtime.input_manager.stop_keyboard(sess.control_id, reason="Stopped by Windows user")
        self._reload_keyboard_status()

    def _refresh_apps_inventory(self) -> None:
        self.runtime.app_manager.refresh_inventory()
        self._reload_apps()

    def _reload_apps(self) -> None:
        views = self.runtime.app_manager.list_all_with_status()
        self.apps_table.setRowCount(len(views))
        for row_idx, view in enumerate(views):
            rec = view.record
            rt = view.runtime
            status_text = "Unavailable" if not rt.available else ("Running" if rt.running else "Stopped")
            self.apps_table.setItem(row_idx, 0, QTableWidgetItem(rec.display_name))
            self.apps_table.setItem(row_idx, 1, QTableWidgetItem(rec.source))
            self.apps_table.setItem(row_idx, 2, QTableWidgetItem(rec.adapter_type))
            self.apps_table.setItem(row_idx, 3, QTableWidgetItem(status_text))

            toggle_btn = QPushButton("Approved (Disable)" if rec.is_approved else "Approve")
            if rec.is_approved:
                toggle_btn.setStyleSheet("background-color: #065F46; border-color: #059669;")
            toggle_btn.clicked.connect(
                lambda _=False, aid=rec.id, next_val=(not rec.is_approved): self._toggle_app_approval(aid, next_val)
            )
            self.apps_table.setCellWidget(row_idx, 4, toggle_btn)

    def _toggle_app_approval(self, app_id: str, approved: bool) -> None:
        self.runtime.app_manager.set_approval(app_id, approved)
        self._reload_apps()

    def _check_pending_pairings(self) -> None:
        pending = self.runtime.pairing_repo.list_awaiting_confirmation()
        for req in pending:
            if req.id in self._prompted_pairings:
                continue
            self._prompted_pairings.add(req.id)
            reply = QMessageBox.question(
                self,
                "Confirm Device Pairing",
                f"Allow Android device '{req.device_name or 'Unknown'}' ({req.device_model or 'Unknown model'}) to pair with this laptop?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            try:
                if reply == QMessageBox.StandardButton.Yes:
                    self.runtime.pairing_service.approve_pairing(req.id)
                else:
                    self.runtime.pairing_service.reject_pairing(req.id)
            except Exception as exc:
                QMessageBox.warning(self, "Pairing Error", str(exc))

    def _reload_devices(self) -> None:
        devices = self.runtime.device_repo.list_all()
        self.devices_table.setRowCount(len(devices))
        for row_idx, dev in enumerate(devices):
            self.devices_table.setItem(row_idx, 0, QTableWidgetItem(dev.device_name))
            self.devices_table.setItem(row_idx, 1, QTableWidgetItem(dev.device_model or "-"))
            self.devices_table.setItem(row_idx, 2, QTableWidgetItem(dev.status))
            self.devices_table.setItem(row_idx, 3, QTableWidgetItem(dev.last_seen_at or "-"))

            revoke_btn = QPushButton("Revoke" if dev.status == "active" else "Revoked")
            revoke_btn.setEnabled(dev.status == "active")
            revoke_btn.clicked.connect(lambda _=False, did=dev.id: self._revoke_device(did))
            self.devices_table.setCellWidget(row_idx, 4, revoke_btn)

    def _revoke_device(self, device_id: str) -> None:
        self.runtime.pairing_service.revoke_device(device_id)
        self._refresh_ui()

    def _reload_events(self) -> None:
        events = self.runtime.event_repo.list_recent(limit=20)
        self.events_table.setRowCount(len(events))
        for row_idx, ev in enumerate(events):
            self.events_table.setItem(row_idx, 0, QTableWidgetItem(ev.created_at[:19]))
            self.events_table.setItem(row_idx, 1, QTableWidgetItem(ev.event_type))
            self.events_table.setItem(row_idx, 2, QTableWidgetItem("OK" if ev.success else "FAIL"))
            self.events_table.setItem(row_idx, 3, QTableWidgetItem(ev.detail or ""))

    def closeEvent(self, event) -> None:
        self._refresh_timer.stop()
        self.stop_agent()
        self.runtime.db.close()
        super().closeEvent(event)

    # ------------------------------------------------------------------
    # Phase 4: Terminal Manager Tab
    # ------------------------------------------------------------------

    def _build_terminal_tab(self) -> None:
        tab = QWidget()
        self.tabs.addTab(tab, "Terminal Manager")
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)
        layout.setContentsMargins(16, 16, 16, 16)

        # Status bar
        status_frame = QFrame()
        status_frame.setStyleSheet("background-color: #111827; border: 1px solid #1F2937; border-radius: 6px;")
        status_layout = QHBoxLayout(status_frame)
        self.term_status_label = QLabel("Terminal Activity: Idle")
        self.term_status_label.setStyleSheet("color: #94A3B8; font-weight: 600; border: none;")
        self.stop_all_term_btn = QPushButton("Stop All Terminal Activity")
        self.stop_all_term_btn.setStyleSheet("background-color: #991B1B; border-color: #DC2626;")
        self.stop_all_term_btn.clicked.connect(self._stop_all_terminal_activity)
        status_layout.addWidget(self.term_status_label)
        status_layout.addStretch()
        status_layout.addWidget(self.stop_all_term_btn)
        layout.addWidget(status_frame)

        # Approved Working Directories
        dir_header = QHBoxLayout()
        dir_title = QLabel("Approved Working Directories")
        dir_title.setStyleSheet("font-size: 13px; font-weight: 600;")
        add_dir_btn = QPushButton("Add Directory")
        add_dir_btn.setStyleSheet("background-color: #0284C7; border-color: #0369A1;")
        add_dir_btn.clicked.connect(self._add_terminal_directory)
        dir_header.addWidget(dir_title)
        dir_header.addStretch()
        dir_header.addWidget(add_dir_btn)
        layout.addLayout(dir_header)

        self.term_dirs_table = QTableWidget(0, 3)
        self.term_dirs_table.setHorizontalHeaderLabels(["Label", "Path", "Action"])
        self.term_dirs_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.term_dirs_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.term_dirs_table.setMaximumHeight(120)
        layout.addWidget(self.term_dirs_table)

        # Pending Command Approvals & Active Sessions
        pending_title = QLabel("Pending & Recent Commands")
        pending_title.setStyleSheet("font-size: 13px; font-weight: 600;")
        layout.addWidget(pending_title)

        self.term_cmds_table = QTableWidget(0, 6)
        self.term_cmds_table.setHorizontalHeaderLabels(["Command", "Working Dir", "Status", "Exit", "Risk", "Actions"])
        self.term_cmds_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.term_cmds_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.term_cmds_table.setMaximumHeight(150)
        layout.addWidget(self.term_cmds_table)

        sess_title = QLabel("Terminal Sessions")
        sess_title.setStyleSheet("font-size: 13px; font-weight: 600;")
        layout.addWidget(sess_title)

        self.term_sessions_table = QTableWidget(0, 4)
        self.term_sessions_table.setHorizontalHeaderLabels(["Working Dir", "Status", "Running Cmd", "Action"])
        self.term_sessions_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.term_sessions_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.term_sessions_table.setMaximumHeight(120)
        layout.addWidget(self.term_sessions_table)

        out_title = QLabel("Command Output Preview (stdout / stderr)")
        out_title.setStyleSheet("font-size: 13px; font-weight: 600;")
        layout.addWidget(out_title)

        self.term_output_view = QPlainTextEdit()
        self.term_output_view.setReadOnly(True)
        self.term_output_view.setStyleSheet(
            "background-color: #020617; color: #E2E8F0; font-family: Consolas; font-size: 12px; border: 1px solid #1F2937;"
        )
        layout.addWidget(self.term_output_view)

    def _add_terminal_directory(self) -> None:
        selected = QFileDialog.getExistingDirectory(self, "Select Approved Working Directory")
        if not selected:
            return
        try:
            self.runtime.terminal_manager.add_approved_directory(selected)
            self._reload_terminal_ui()
        except Exception as exc:
            QMessageBox.warning(self, "Directory Error", str(exc))

    def _remove_terminal_directory(self, directory_id: str) -> None:
        self.runtime.terminal_manager.remove_approved_directory(directory_id)
        self._reload_terminal_ui()

    def _stop_all_terminal_activity(self) -> None:
        try:
            self.runtime.terminal_manager.run_threadsafe(self.runtime.terminal_manager.stop_all())
        except Exception as exc:
            QMessageBox.warning(self, "Terminal Error", str(exc))
        self._reload_terminal_ui()

    def _approve_terminal_command(self, command_id: str) -> None:
        try:
            self.runtime.terminal_manager.run_threadsafe(
                self.runtime.terminal_manager.approve_command(command_id)
            )
        except Exception as exc:
            QMessageBox.warning(self, "Approve Error", str(exc))
        self._reload_terminal_ui()

    def _reject_terminal_command(self, command_id: str) -> None:
        try:
            self.runtime.terminal_manager.run_threadsafe(
                self.runtime.terminal_manager.reject_command(command_id)
            )
        except Exception as exc:
            QMessageBox.warning(self, "Reject Error", str(exc))
        self._reload_terminal_ui()

    def _stop_terminal_command(self, command_id: str) -> None:
        try:
            self.runtime.terminal_manager.run_threadsafe(
                self.runtime.terminal_manager.stop_command(command_id)
            )
        except Exception as exc:
            QMessageBox.warning(self, "Stop Error", str(exc))
        self._reload_terminal_ui()

    def _close_terminal_session(self, session_id: str) -> None:
        try:
            self.runtime.terminal_manager.run_threadsafe(
                self.runtime.terminal_manager.close_session(session_id)
            )
        except Exception as exc:
            QMessageBox.warning(self, "Close Session Error", str(exc))
        self._reload_terminal_ui()

    def _check_pending_terminal_commands(self) -> None:
        pending = self.runtime.terminal_manager.list_pending_approvals()
        for cmd in pending:
            if not cmd.is_high_risk:
                continue
            if cmd.command_id in self._prompted_commands:
                continue
            self._prompted_commands.add(cmd.command_id)
            risk_warn = (
                f"\n\nWARNING: {cmd.risk_reason}"
                if cmd.risk_reason
                else ""
            )
            reply = QMessageBox.question(
                self,
                "Confirm Shutdown / Restart Command",
                f"Allow this shutdown/restart command?\n\nCommand: {cmd.command_text}\nDirectory: {cmd.working_dir}{risk_warn}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._approve_terminal_command(cmd.command_id)
            else:
                self._reject_terminal_command(cmd.command_id)

    def _reload_terminal_ui(self) -> None:
        tm = self.runtime.terminal_manager
        dirs = tm.list_approved_directories()
        self.term_dirs_table.setRowCount(len(dirs))
        for i, d in enumerate(dirs):
            self.term_dirs_table.setItem(i, 0, QTableWidgetItem(d.label))
            self.term_dirs_table.setItem(i, 1, QTableWidgetItem(d.path))
            rm_btn = QPushButton("Remove")
            rm_btn.clicked.connect(lambda _=False, did=d.id: self._remove_terminal_directory(did))
            self.term_dirs_table.setCellWidget(i, 2, rm_btn)

        cmds = tm.list_commands()[:15]
        running_count = sum(1 for c in cmds if c.status == "running")
        if running_count > 0:
            self.term_status_label.setText(f"TERMINAL ACTIVE ({running_count} running)")
            self.term_status_label.setStyleSheet("color: #34D399; font-weight: 700; border: none;")
        else:
            self.term_status_label.setText("Terminal Activity: Idle")
            self.term_status_label.setStyleSheet("color: #94A3B8; font-weight: 600; border: none;")

        self.term_cmds_table.setRowCount(len(cmds))
        for i, c in enumerate(cmds):
            self.term_cmds_table.setItem(i, 0, QTableWidgetItem(c.command_text))
            self.term_cmds_table.setItem(i, 1, QTableWidgetItem(c.working_dir))
            self.term_cmds_table.setItem(i, 2, QTableWidgetItem(c.status))
            self.term_cmds_table.setItem(i, 3, QTableWidgetItem("-" if c.exit_code is None else str(c.exit_code)))
            self.term_cmds_table.setItem(i, 4, QTableWidgetItem("HIGH" if c.is_high_risk else "Normal"))
            if c.status == "pending_approval":
                act_widget = QWidget()
                act_box = QHBoxLayout(act_widget)
                act_box.setContentsMargins(2, 2, 2, 2)
                app_btn = QPushButton("Approve")
                app_btn.clicked.connect(lambda _=False, cid=c.command_id: self._approve_terminal_command(cid))
                rej_btn = QPushButton("Reject")
                rej_btn.clicked.connect(lambda _=False, cid=c.command_id: self._reject_terminal_command(cid))
                act_box.addWidget(app_btn)
                act_box.addWidget(rej_btn)
                self.term_cmds_table.setCellWidget(i, 5, act_widget)
            elif c.status == "running":
                stop_btn = QPushButton("Stop")
                stop_btn.clicked.connect(lambda _=False, cid=c.command_id: self._stop_terminal_command(cid))
                self.term_cmds_table.setCellWidget(i, 5, stop_btn)
            else:
                self.term_cmds_table.setItem(i, 5, QTableWidgetItem("-"))

        sessions = tm.list_sessions()[:15]
        self.term_sessions_table.setRowCount(len(sessions))
        for i, s in enumerate(sessions):
            self.term_sessions_table.setItem(i, 0, QTableWidgetItem(s.working_dir))
            self.term_sessions_table.setItem(i, 1, QTableWidgetItem(s.status))
            self.term_sessions_table.setItem(i, 2, QTableWidgetItem(s.running_command_id or "-"))
            if s.status == "active":
                close_btn = QPushButton("Close")
                close_btn.clicked.connect(lambda _=False, sid=s.session_id: self._close_terminal_session(sid))
                self.term_sessions_table.setCellWidget(i, 3, close_btn)
            else:
                self.term_sessions_table.setItem(i, 3, QTableWidgetItem("-"))

        if cmds:
            latest = cmds[0]
            preview = f"$ {latest.command_text}  [{latest.status}, exit={latest.exit_code}]\n"
            if latest.stdout_preview:
                preview += latest.stdout_preview
            if latest.stderr_preview:
                preview += f"\n[stderr]\n{latest.stderr_preview}"
            self.term_output_view.setPlainText(preview)

    # ------------------------------------------------------------------
    # Phase 5: Antigravity Manager Tab
    # ------------------------------------------------------------------

    def _build_antigravity_tab(self) -> None:
        tab = QWidget()
        self.tabs.addTab(tab, "Antigravity Manager")
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)
        layout.setContentsMargins(16, 16, 16, 16)

        # Status & Controls Bar
        status_frame = QFrame()
        status_frame.setStyleSheet("background-color: #111827; border: 1px solid #1F2937; border-radius: 6px;")
        s_layout = QHBoxLayout(status_frame)
        self.ag_status_label = QLabel("Antigravity: Checking...")
        self.ag_status_label.setStyleSheet("color: #94A3B8; font-weight: 600; border: none;")
        self.ag_launch_btn = QPushButton("Launch Antigravity")
        self.ag_launch_btn.setStyleSheet("background-color: #0284C7; border-color: #0369A1;")
        self.ag_launch_btn.clicked.connect(lambda: self._ag_launch(None))
        self.ag_queue_btn = QPushButton("Pause Queue")
        self.ag_queue_btn.clicked.connect(self._ag_toggle_queue)
        self.ag_stop_btn = QPushButton("Stop Automation")
        self.ag_stop_btn.setStyleSheet("background-color: #991B1B; border-color: #DC2626;")
        self.ag_stop_btn.clicked.connect(self._ag_stop_automation)
        s_layout.addWidget(self.ag_status_label)
        s_layout.addStretch()
        s_layout.addWidget(self.ag_launch_btn)
        s_layout.addWidget(self.ag_queue_btn)
        s_layout.addWidget(self.ag_stop_btn)
        layout.addWidget(status_frame)

        # Approved Development Projects
        proj_header = QHBoxLayout()
        proj_title = QLabel("Approved Development Projects")
        proj_title.setStyleSheet("font-size: 13px; font-weight: 600;")
        add_proj_btn = QPushButton("Add Project")
        add_proj_btn.setStyleSheet("background-color: #0284C7; border-color: #0369A1;")
        add_proj_btn.clicked.connect(self._ag_add_project)
        proj_header.addWidget(proj_title)
        proj_header.addStretch()
        proj_header.addWidget(add_proj_btn)
        layout.addLayout(proj_header)

        self.ag_projects_table = QTableWidget(0, 3)
        self.ag_projects_table.setHorizontalHeaderLabels(["Project Name", "Path", "Actions"])
        self.ag_projects_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.ag_projects_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.ag_projects_table.setMaximumHeight(130)
        layout.addWidget(self.ag_projects_table)

        # Task Queue
        q_title = QLabel("Antigravity Task Queue")
        q_title.setStyleSheet("font-size: 13px; font-weight: 600;")
        layout.addWidget(q_title)

        self.ag_tasks_table = QTableWidget(0, 5)
        self.ag_tasks_table.setHorizontalHeaderLabels(["#", "Project", "Prompt", "Status", "Actions"])
        self.ag_tasks_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.ag_tasks_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.ag_tasks_table)

    def _ag_add_project(self) -> None:
        selected = QFileDialog.getExistingDirectory(self, "Select Development Project Directory")
        if not selected:
            return
        try:
            self.runtime.antigravity_manager.register_project(selected)
            self._reload_antigravity_ui()
        except Exception as exc:
            QMessageBox.warning(self, "Project Error", str(exc))

    def _ag_remove_project(self, project_id: str) -> None:
        self.runtime.antigravity_manager.remove_project(project_id)
        self._reload_antigravity_ui()

    def _ag_launch(self, project_id: Optional[str]) -> None:
        try:
            self.runtime.antigravity_manager.launch_project(project_id)
            self._reload_antigravity_ui()
        except Exception as exc:
            QMessageBox.warning(self, "Antigravity Launch Error", str(exc))

    def _ag_toggle_queue(self) -> None:
        q = self.runtime.antigravity_manager.get_queue()
        if q.state == "running":
            self.runtime.antigravity_manager.run_threadsafe(self.runtime.antigravity_manager.pause_queue())
        else:
            self.runtime.antigravity_manager.run_threadsafe(self.runtime.antigravity_manager.resume_queue())
        self._reload_antigravity_ui()

    def _ag_stop_automation(self) -> None:
        self.runtime.antigravity_manager.stop_automation()
        self.runtime.media_service.stop_all()
        self._reload_antigravity_ui()

    def _ag_approve_task(self, task_id: str) -> None:
        try:
            self.runtime.antigravity_manager.run_threadsafe(self.runtime.antigravity_manager.approve_task(task_id))
        except Exception as exc:
            QMessageBox.warning(self, "Approve Error", str(exc))
        self._reload_antigravity_ui()

    def _ag_reject_task(self, task_id: str) -> None:
        try:
            self.runtime.antigravity_manager.run_threadsafe(self.runtime.antigravity_manager.reject_task(task_id))
        except Exception as exc:
            QMessageBox.warning(self, "Reject Error", str(exc))
        self._reload_antigravity_ui()

    def _ag_mark_done(self, task_id: str) -> None:
        self.runtime.antigravity_manager.run_threadsafe(self.runtime.antigravity_manager.mark_task_completed(task_id))
        self._reload_antigravity_ui()

    def _ag_mark_failed(self, task_id: str) -> None:
        self.runtime.antigravity_manager.run_threadsafe(self.runtime.antigravity_manager.mark_task_failed(task_id))
        self._reload_antigravity_ui()

    def _check_pending_antigravity_tasks(self) -> None:
        pending = self.runtime.antigravity_manager.list_pending_approvals()
        for task in pending:
            if task.task_id in self._prompted_ag_tasks:
                continue
            self._prompted_ag_tasks.add(task.task_id)
            reply = QMessageBox.question(
                self,
                "Confirm Antigravity Prompt Submission",
                f"Submit prompt to Antigravity?\n\nProject: {task.project_name}\nPrompt:\n{task.prompt_text}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._ag_approve_task(task.task_id)
            else:
                self._ag_reject_task(task.task_id)

    def _reload_antigravity_ui(self) -> None:
        ag = self.runtime.antigravity_manager
        st = ag.get_status()
        ws_txt = st.active_workspace or "None"
        auto_txt = " | AUTOMATION ACTIVE" if st.automation_active else ""
        state_txt = "Running" if st.running else ("Installed (Stopped)" if st.installed else "Not Installed")
        self.ag_status_label.setText(
            f"Antigravity: {state_txt} | Workspace: {ws_txt} | Queue: {st.queue_state.upper()}{auto_txt}"
        )
        self.ag_status_label.setStyleSheet(
            "color: #34D399; font-weight: 700; border: none;"
            if st.running
            else "color: #94A3B8; font-weight: 600; border: none;"
        )
        self.ag_queue_btn.setText("Resume Queue" if st.queue_state == "paused" else "Pause Queue")

        projects = ag.list_projects()
        self.ag_projects_table.setRowCount(len(projects))
        for i, p in enumerate(projects):
            self.ag_projects_table.setItem(i, 0, QTableWidgetItem(p.name))
            self.ag_projects_table.setItem(i, 1, QTableWidgetItem(p.path))
            w = QWidget()
            box = QHBoxLayout(w)
            box.setContentsMargins(2, 2, 2, 2)
            open_btn = QPushButton("Open")
            open_btn.clicked.connect(lambda _=False, pid=p.id: self._ag_launch(pid))
            rm_btn = QPushButton("Remove")
            rm_btn.clicked.connect(lambda _=False, pid=p.id: self._ag_remove_project(pid))
            box.addWidget(open_btn)
            box.addWidget(rm_btn)
            self.ag_projects_table.setCellWidget(i, 2, w)

        tasks = ag.list_tasks()[:25]
        self.ag_tasks_table.setRowCount(len(tasks))
        for i, t in enumerate(tasks):
            self.ag_tasks_table.setItem(i, 0, QTableWidgetItem(str(t.queue_position)))
            self.ag_tasks_table.setItem(i, 1, QTableWidgetItem(t.project_name))
            self.ag_tasks_table.setItem(i, 2, QTableWidgetItem(t.prompt_text[:80]))
            self.ag_tasks_table.setItem(i, 3, QTableWidgetItem(t.status))
            w = QWidget()
            box = QHBoxLayout(w)
            box.setContentsMargins(2, 2, 2, 2)
            if t.status == "waiting_for_approval":
                b1 = QPushButton("Approve")
                b1.clicked.connect(lambda _=False, tid=t.task_id: self._ag_approve_task(tid))
                b2 = QPushButton("Reject")
                b2.clicked.connect(lambda _=False, tid=t.task_id: self._ag_reject_task(tid))
                box.addWidget(b1)
                box.addWidget(b2)
            elif t.status in ("running", "submitting", "needs_attention"):
                b1 = QPushButton("Done")
                b1.clicked.connect(lambda _=False, tid=t.task_id: self._ag_mark_done(tid))
                b2 = QPushButton("Fail")
                b2.clicked.connect(lambda _=False, tid=t.task_id: self._ag_mark_failed(tid))
                box.addWidget(b1)
                box.addWidget(b2)
            self.ag_tasks_table.setCellWidget(i, 4, w)

    # ------------------------------------------------------------------
    # Phase 6: Media & Screen Recording Tab
    # ------------------------------------------------------------------

    def _build_media_tab(self) -> None:
        tab = QWidget()
        self.tabs.addTab(tab, "Media & Recording")
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)
        layout.setContentsMargins(16, 16, 16, 16)

        status_frame = QFrame()
        status_frame.setStyleSheet("background-color: #111827; border: 1px solid #1F2937; border-radius: 6px;")
        s_layout = QHBoxLayout(status_frame)
        self.media_rec_label = QLabel("Screen Recording: Idle")
        self.media_rec_label.setStyleSheet("color: #94A3B8; font-weight: 600; border: none;")
        self.media_storage_label = QLabel("Storage: 0 MB")
        self.media_storage_label.setStyleSheet("color: #94A3B8; font-size: 12px; border: none;")
        self.media_stop_rec_btn = QPushButton("Stop Recording")
        self.media_stop_rec_btn.setStyleSheet("background-color: #991B1B; border-color: #DC2626;")
        self.media_stop_rec_btn.setEnabled(False)
        self.media_stop_rec_btn.clicked.connect(self._stop_active_recording)
        s_layout.addWidget(self.media_rec_label)
        s_layout.addStretch()
        s_layout.addWidget(self.media_storage_label)
        s_layout.addWidget(self.media_stop_rec_btn)
        layout.addWidget(status_frame)

        self.media_notice_label = QLabel("")
        self.media_notice_label.setStyleSheet("color: #38BDF8; font-size: 12px;")
        layout.addWidget(self.media_notice_label)

        self.media_table = QTableWidget(0, 6)
        self.media_table.setHorizontalHeaderLabels(["Filename", "Type", "Dimensions", "Duration", "Size", "Status"])
        self.media_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.media_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.media_table)

    def _stop_active_recording(self) -> None:
        self.runtime.media_service.stop_recording()
        self._reload_media_ui()

    def _check_pending_recordings(self) -> None:
        st = self.runtime.media_service.get_recording_status()
        if st.status != "pending_approval" or not st.recording_id:
            return
        if st.recording_id in self._prompted_recordings:
            return
        self._prompted_recordings.add(st.recording_id)
        reply = QMessageBox.question(
            self,
            "Confirm Screen Recording",
            f"Allow Android device '{st.device_name or 'Paired Device'}' to record your Windows desktop screen ({st.fps} FPS)?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        try:
            if reply == QMessageBox.StandardButton.Yes:
                self.runtime.media_service.approve_recording(st.recording_id)
            else:
                self.runtime.media_service.reject_recording(st.recording_id)
        except Exception as exc:
            QMessageBox.warning(self, "Recording Error", str(exc))

    def _reload_media_ui(self) -> None:
        ms = self.runtime.media_service
        st = ms.get_recording_status()
        if st.status == "recording":
            self.media_rec_label.setText(f"SCREEN RECORDING ACTIVE • {st.duration_seconds:.1f}s ({st.fps} FPS)")
            self.media_rec_label.setStyleSheet("color: #F87171; font-weight: 700; border: none;")
            self.media_stop_rec_btn.setEnabled(True)
        elif st.status == "finalizing":
            self.media_rec_label.setText("Screen Recording: Finalizing MP4...")
            self.media_rec_label.setStyleSheet("color: #FBBF24; font-weight: 600; border: none;")
            self.media_stop_rec_btn.setEnabled(False)
        else:
            self.media_rec_label.setText(f"Screen Recording: {st.status.capitalize()}")
            self.media_rec_label.setStyleSheet("color: #94A3B8; font-weight: 600; border: none;")
            self.media_stop_rec_btn.setEnabled(False)

        usage = ms.storage_usage()
        used_mb = usage.used_bytes / (1024 * 1024)
        limit_mb = usage.limit_bytes / (1024 * 1024)
        warn_txt = " (LOW STORAGE WARNING)" if usage.warning else ""
        self.media_storage_label.setText(f"Storage: {used_mb:.1f} / {limit_mb:.0f} MB{warn_txt}")
        self.media_notice_label.setText(ms.last_notice or "")

        items = ms.list_media()[:30]
        self.media_table.setRowCount(len(items))
        for i, item in enumerate(items):
            size_kb = item.file_size / 1024
            dur = f"{item.duration_seconds:.1f}s" if item.media_type == "recording" else "-"
            self.media_table.setItem(i, 0, QTableWidgetItem(item.filename))
            self.media_table.setItem(i, 1, QTableWidgetItem(item.media_type))
            self.media_table.setItem(i, 2, QTableWidgetItem(f"{item.width}x{item.height}"))
            self.media_table.setItem(i, 3, QTableWidgetItem(dur))
            self.media_table.setItem(i, 4, QTableWidgetItem(f"{size_kb:.1f} KB"))
            self.media_table.setItem(i, 5, QTableWidgetItem(item.status))

    # ------------------------------------------------------------------
    # Phase 7: File Access & System Controls Tab
    # ------------------------------------------------------------------

    def _build_files_and_system_tab(self) -> None:
        tab = QWidget()
        self.tabs.addTab(tab, "File Access & System")
        layout = QVBoxLayout(tab)
        layout.setSpacing(12)
        layout.setContentsMargins(16, 16, 16, 16)

        sys_frame = QFrame()
        sys_frame.setStyleSheet("background-color: #111827; border: 1px solid #1F2937; border-radius: 6px;")
        s_layout = QHBoxLayout(sys_frame)
        self.sys_power_label = QLabel("Power: Unknown")
        self.sys_power_label.setStyleSheet("color: #38BDF8; font-weight: 600; border: none;")
        self.sys_volume_label = QLabel("Volume: --%")
        self.sys_volume_label.setStyleSheet("color: #E2E8F0; font-weight: 600; border: none;")
        self.sys_storage_label = QLabel("Storage: --")
        self.sys_storage_label.setStyleSheet("color: #94A3B8; font-size: 12px; border: none;")
        s_layout.addWidget(self.sys_power_label)
        s_layout.addSpacing(18)
        s_layout.addWidget(self.sys_volume_label)
        s_layout.addStretch()
        s_layout.addWidget(self.sys_storage_label)
        layout.addWidget(sys_frame)

        roots_header = QHBoxLayout()
        roots_title = QLabel("Approved File Manager Directories")
        roots_title.setStyleSheet("font-size: 14px; font-weight: 600;")
        self.add_file_root_btn = QPushButton("Add Approved Folder...")
        self.add_file_root_btn.setStyleSheet("background-color: #0284C7; border-color: #0369A1;")
        self.add_file_root_btn.clicked.connect(self._add_approved_file_root)
        roots_header.addWidget(roots_title)
        roots_header.addStretch()
        roots_header.addWidget(self.add_file_root_btn)
        layout.addLayout(roots_header)

        self.file_roots_table = QTableWidget(0, 4)
        self.file_roots_table.setHorizontalHeaderLabels(["Label", "Windows Path", "Status", "Action"])
        self.file_roots_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.file_roots_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.file_roots_table)

        transfers_title = QLabel("File Transfers")
        transfers_title.setStyleSheet("font-size: 14px; font-weight: 600;")
        layout.addWidget(transfers_title)

        self.file_transfers_table = QTableWidget(0, 5)
        self.file_transfers_table.setHorizontalHeaderLabels(["File", "Direction", "Progress", "Status", "Action"])
        self.file_transfers_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.file_transfers_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.file_transfers_table)

        events_title = QLabel("Recent File & System Audit Events")
        events_title.setStyleSheet("font-size: 14px; font-weight: 600;")
        layout.addWidget(events_title)

        self.file_events_table = QTableWidget(0, 5)
        self.file_events_table.setHorizontalHeaderLabels(["Time (UTC)", "Operation", "Target", "Status", "Details"])
        self.file_events_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.file_events_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.file_events_table)

    def _add_approved_file_root(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Approved Folder for Android File Manager")
        if not folder:
            return
        try:
            self.runtime.file_service.add_approved_directory(folder)
            self._reload_files_and_system_ui()
        except Exception as exc:
            QMessageBox.warning(self, "Folder Approval Rejected", str(exc))

    def _revoke_approved_file_root(self, dir_id: str) -> None:
        self.runtime.file_service.remove_approved_directory(dir_id)
        self._reload_files_and_system_ui()

    def _cancel_file_transfer(self, transfer_id: str) -> None:
        self.runtime.file_service.transfers.cancel_transfer(transfer_id)
        self._reload_files_and_system_ui()

    def _reload_files_and_system_ui(self) -> None:
        try:
            power = self.runtime.system_service.get_power()
            if power.has_battery and power.battery_percent is not None:
                self.sys_power_label.setText(f"Battery: {power.battery_percent:.0f}% ({power.status_text})")
            else:
                self.sys_power_label.setText(f"Power: {power.status_text}")
            vol = self.runtime.system_service.get_volume()
            if vol.available:
                mute_txt = " (Muted)" if vol.is_muted else ""
                self.sys_volume_label.setText(f"Volume: {vol.volume_percent}%{mute_txt}")
            else:
                self.sys_volume_label.setText("Volume: Unavailable")
            storage = self.runtime.system_service.get_storage()
            if storage.drives:
                d0 = storage.drives[0]
                free_gb = d0.free_bytes / (1024**3)
                tot_gb = d0.total_bytes / (1024**3)
                self.sys_storage_label.setText(f"{d0.mountpoint} {free_gb:.1f} GB free / {tot_gb:.1f} GB")
        except Exception:
            pass

        roots = self.runtime.file_service.list_approved_directories_admin()
        self.file_roots_table.setRowCount(len(roots))
        for i, r in enumerate(roots):
            self.file_roots_table.setItem(i, 0, QTableWidgetItem(r.label))
            self.file_roots_table.setItem(i, 1, QTableWidgetItem(r.root_path))
            self.file_roots_table.setItem(i, 2, QTableWidgetItem("Approved" if r.enabled else "Disabled"))
            btn = QPushButton("Revoke")
            btn.setStyleSheet("background-color: #991B1B; border-color: #DC2626;")
            btn.clicked.connect(lambda _=False, did=r.dir_id: self._revoke_approved_file_root(did))
            self.file_roots_table.setCellWidget(i, 3, btn)

        transfers = self.runtime.file_service.transfers.list_transfers(limit=20)
        self.file_transfers_table.setRowCount(len(transfers))
        for i, t in enumerate(transfers):
            pct = int((t.transferred_bytes / t.total_bytes) * 100) if t.total_bytes > 0 else 100
            self.file_transfers_table.setItem(i, 0, QTableWidgetItem(t.file_name))
            self.file_transfers_table.setItem(i, 1, QTableWidgetItem(t.direction))
            self.file_transfers_table.setItem(i, 2, QTableWidgetItem(f"{pct}% ({t.transferred_bytes}/{t.total_bytes})"))
            self.file_transfers_table.setItem(i, 3, QTableWidgetItem(t.status))
            if t.status in ("pending", "active"):
                cbtn = QPushButton("Cancel")
                cbtn.clicked.connect(lambda _=False, tid=t.transfer_id: self._cancel_file_transfer(tid))
                self.file_transfers_table.setCellWidget(i, 4, cbtn)
            else:
                self.file_transfers_table.setItem(i, 4, QTableWidgetItem("-"))

        events = self.runtime.file_service.list_events(limit=25)
        self.file_events_table.setRowCount(len(events))
        for i, ev in enumerate(events):
            self.file_events_table.setItem(i, 0, QTableWidgetItem(ev.timestamp[:19].replace("T", " ")))
            self.file_events_table.setItem(i, 1, QTableWidgetItem(ev.operation))
            self.file_events_table.setItem(i, 2, QTableWidgetItem(ev.target_path))
            self.file_events_table.setItem(i, 3, QTableWidgetItem(ev.status))
            self.file_events_table.setItem(i, 4, QTableWidgetItem(ev.details))
