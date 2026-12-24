"""High-level Antigravity IDE adapter coordinating detection, launch, prompt submission, and status."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from agent.antigravity.antigravity_controller import (
    AntigravityAutomationError,
    AntigravityController,
)
from agent.antigravity.antigravity_detector import (
    AntigravityDetectionResult,
    AntigravityDetector,
)
from agent.antigravity.antigravity_status import (
    AntigravityStatusMonitor,
    TaskAssessment,
)


class AntigravityAdapter:
    """Facade over Antigravity detection, visible desktop automation, and status monitoring."""

    def __init__(
        self,
        *,
        detector: Optional[AntigravityDetector] = None,
        controller: Optional[AntigravityController] = None,
        status_monitor: Optional[AntigravityStatusMonitor] = None,
    ) -> None:
        self.detector = detector or AntigravityDetector()
        self.controller = controller or AntigravityController()
        self.status_monitor = status_monitor or AntigravityStatusMonitor()

    def get_detection(self) -> AntigravityDetectionResult:
        return self.detector.detect()

    def launch(self, project_path: Optional[Path] = None) -> AntigravityDetectionResult:
        det = self.detector.detect()
        if not det.installed or not det.executable_path:
            raise AntigravityAutomationError("Antigravity IDE is not installed on this laptop")
        self.controller.clear_stop()
        self.controller.launch_antigravity(det.executable_path, project_path=project_path)
        return self.detector.detect()

    def submit_prompt(self, prompt_text: str) -> TaskAssessment:
        det = self.detector.detect()
        if not det.running:
            raise AntigravityAutomationError("Antigravity IDE is not running")
        self.controller.clear_stop()
        self.controller.submit_prompt_visibly(hwnd=det.window_handle, prompt_text=prompt_text)
        post_det = self.detector.detect()
        return self.status_monitor.assess_after_submit(detection=post_det)

    def stop_automation(self) -> None:
        self.controller.request_stop()
