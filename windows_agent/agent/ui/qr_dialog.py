"""QR code pairing dialog for the PySide6 desktop interface."""

from __future__ import annotations

import io
import json
from datetime import datetime, timezone

import qrcode
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QVBoxLayout

from agent.pairing.service import PairingChallengeBundle


class QrPairingDialog(QDialog):
    """Displays a one-time pairing QR code with live expiration countdown."""

    def __init__(self, bundle: PairingChallengeBundle, parent=None) -> None:
        super().__init__(parent)
        self.bundle = bundle
        self.setWindowTitle("Pair Android Device")
        self.setFixedSize(360, 440)
        self.setStyleSheet("background-color: #12151C; color: #F1F5F9;")

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(12)

        title = QLabel("Scan with LaptopControl Android")
        title.setStyleSheet("font-size: 16px; font-weight: 600;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        qr_label = QLabel()
        qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qr_label.setPixmap(self._render_qr_pixmap(json.dumps(bundle.qr_payload)))
        layout.addWidget(qr_label)

        host = bundle.qr_payload.get("host", "")
        port = bundle.qr_payload.get("port", "")
        addr_label = QLabel(f"Local Address: {host}:{port}")
        addr_label.setStyleSheet("color: #94A3B8; font-size: 12px;")
        addr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(addr_label)

        self.countdown_label = QLabel()
        self.countdown_label.setStyleSheet("color: #38BDF8; font-size: 13px; font-weight: 500;")
        self.countdown_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.countdown_label)

        close_btn = QPushButton("Close")
        close_btn.setStyleSheet(
            "background-color: #1E293B; color: #F1F5F9; padding: 8px 20px; border-radius: 6px;"
        )
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._update_countdown)
        self._timer.start(500)
        self._update_countdown()

    @staticmethod
    def _render_qr_pixmap(data: str) -> QPixmap:
        qr = qrcode.QRCode(border=2, box_size=8)
        qr.add_data(data)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        pixmap = QPixmap()
        pixmap.loadFromData(buf.getvalue(), "PNG")
        return pixmap.scaled(260, 260, Qt.AspectRatioMode.KeepAspectRatio)

    def _update_countdown(self) -> None:
        expires = datetime.fromisoformat(self.bundle.expires_at)
        remaining = int((expires - datetime.now(timezone.utc)).total_seconds())
        if remaining <= 0:
            self.countdown_label.setText("QR code expired. Generate a new one.")
            self.countdown_label.setStyleSheet("color: #F87171; font-size: 13px;")
            self._timer.stop()
        else:
            self.countdown_label.setText(f"Expires in {remaining}s")
