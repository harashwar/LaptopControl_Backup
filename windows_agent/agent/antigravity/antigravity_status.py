"""Confidence-based observable task status assessment for Antigravity tasks."""

from __future__ import annotations

from dataclasses import dataclass

from agent.antigravity.antigravity_detector import AntigravityDetectionResult


@dataclass(frozen=True)
class TaskAssessment:
    status: str  # 'running', 'completed', 'failed', 'needs_attention'
    confidence: float
    summary: str


class AntigravityStatusMonitor:
    """Evaluates observable Antigravity signals without fabricating completion."""

    def assess_after_submit(
        self,
        *,
        detection: AntigravityDetectionResult,
        explicit_result: str | None = None,
        explicit_success: bool | None = None,
    ) -> TaskAssessment:
        # 1. Explicit user/adapter verification signal
        if explicit_success is True:
            return TaskAssessment(
                status="completed",
                confidence=1.0,
                summary=explicit_result or "Verified completed",
            )
        if explicit_success is False:
            return TaskAssessment(
                status="failed",
                confidence=1.0,
                summary=explicit_result or "Task failed",
            )

        # 2. If Antigravity closed unexpectedly -> needs_attention
        if not detection.running:
            return TaskAssessment(
                status="needs_attention",
                confidence=0.2,
                summary="Antigravity closed unexpectedly; completion unverified.",
            )

        # 3. Idle time alone is NEVER treated as completion -> remain 'running' or 'needs_attention'
        return TaskAssessment(
            status="running",
            confidence=0.5,
            summary="Submitted to visible Antigravity IDE; awaiting verified completion signal.",
        )
