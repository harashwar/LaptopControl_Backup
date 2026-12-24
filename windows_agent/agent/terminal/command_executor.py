"""Asynchronous subprocess executor with shell=False, chunked streaming, timeout, and tree cleanup."""

from __future__ import annotations

import asyncio
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

from agent.terminal.terminal_security import ParsedCommand

MAX_OUTPUT_BYTES = 256 * 1024  # 256 KB per command
CHUNK_READ_BYTES = 4096


@dataclass(frozen=True)
class CommandExecutionResult:
    exit_code: int | None
    status: str  # 'completed', 'failed', 'stopped', 'timeout'
    output_truncated: bool


class CommandExecutor:
    """Executes an approved command safely via asyncio.create_subprocess_exec (shell=False)."""

    def __init__(self, max_output_bytes: int = MAX_OUTPUT_BYTES) -> None:
        self._max_output_bytes = max_output_bytes

    @staticmethod
    def build_argv(parsed: ParsedCommand) -> list[str]:
        if os.name == "nt":
            # Execute via PowerShell with -NoProfile -NonInteractive and UTF-8 output (shell=False)
            ps_script = (
                "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"
                + parsed.raw_command
            )
            return [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                ps_script,
            ]
        return [parsed.executable, *parsed.args]

    @staticmethod
    async def terminate_process_tree(proc: asyncio.subprocess.Process) -> None:
        if proc.returncode is not None:
            return
        if os.name == "nt" and proc.pid:
            try:
                killer = await asyncio.create_subprocess_exec(
                    "taskkill",
                    "/T",
                    "/F",
                    "/PID",
                    str(proc.pid),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                await asyncio.wait_for(killer.wait(), timeout=5.0)
                return
            except Exception:
                pass
        try:
            proc.kill()
        except ProcessLookupError:
            pass

    async def run(
        self,
        *,
        parsed: ParsedCommand,
        working_dir: Path,
        timeout_seconds: int,
        cancel_event: asyncio.Event,
        on_chunk: Callable[[str, str], Awaitable[None]],
    ) -> CommandExecutionResult:
        argv = self.build_argv(parsed)
        creationflags = 0
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
                subprocess, "CREATE_NEW_PROCESS_GROUP", 0
            )

        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                cwd=str(working_dir),
                stdin=subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                creationflags=creationflags,
            )
        except FileNotFoundError:
            await on_chunk(
                "stderr",
                f"Command '{parsed.executable}' not found on Windows. Try 'dir', 'echo', 'where', or an executable in PATH.\n",
            )
            return CommandExecutionResult(exit_code=-1, status="failed", output_truncated=False)

        total_bytes = 0
        truncated = False
        timed_out = False
        stopped = False

        async def _pump(stream: asyncio.StreamReader | None, channel: str) -> None:
            nonlocal total_bytes, truncated
            if stream is None:
                return
            while True:
                data = await stream.read(CHUNK_READ_BYTES)
                if not data:
                    break
                if total_bytes >= self._max_output_bytes:
                    truncated = True
                    continue
                remaining = self._max_output_bytes - total_bytes
                if len(data) > remaining:
                    data = data[:remaining]
                    truncated = True
                total_bytes += len(data)
                text = data.decode("utf-8", errors="replace")
                await on_chunk(channel, text)

        async def _watch_cancel_and_timeout() -> None:
            nonlocal timed_out, stopped
            cancel_task = asyncio.create_task(cancel_event.wait())
            wait_task = asyncio.create_task(proc.wait())
            try:
                done, _ = await asyncio.wait(
                    {cancel_task, wait_task},
                    timeout=float(timeout_seconds),
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if not done:
                    timed_out = True
                    await self.terminate_process_tree(proc)
                elif cancel_task in done and proc.returncode is None:
                    stopped = True
                    await self.terminate_process_tree(proc)
            finally:
                for t in (cancel_task, wait_task):
                    if not t.done():
                        t.cancel()

        await asyncio.gather(
            _pump(proc.stdout, "stdout"),
            _pump(proc.stderr, "stderr"),
            _watch_cancel_and_timeout(),
        )
        exit_code = await proc.wait()

        if stopped or cancel_event.is_set():
            status = "stopped"
        elif timed_out:
            status = "timeout"
        elif exit_code == 0:
            status = "completed"
        else:
            status = "failed"

        return CommandExecutionResult(
            exit_code=exit_code,
            status=status,
            output_truncated=truncated,
        )
