"""Working-directory canonical validation, symlink/junction escape prevention, PowerShell policy, and delete backups."""

from __future__ import annotations

import os
import shlex
import shutil
import stat
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from agent.config import default_data_dir

MAX_COMMAND_LENGTH = 8000
MAX_DELETE_BACKUP_BYTES = 50 * 1024 * 1024  # 50 MB total safety cap per command
BLOCKED_CONTROL_CHARS = ("\x00",)

DELETE_COMMANDS = frozenset({"rm", "del", "erase", "rmdir", "rd", "remove-item", "ri"})

# Only shutdown/restart and disk/boot-critical commands require explicit Windows confirmation
HIGH_RISK_COMMANDS = frozenset(
    {
        "format",
        "diskpart",
        "bcdedit",
        "shutdown",
        "restart",
        "restart-computer",
        "stop-computer",
    }
)


class TerminalSecurityError(Exception):
    """Raised when a directory or command violates terminal security policy."""


@dataclass(frozen=True)
class ParsedCommand:
    executable: str
    args: list[str]
    raw_command: str
    is_builtin: bool
    is_high_risk: bool
    risk_reason: str | None


def _has_reparse_point(path: Path) -> bool:
    """Return True if path is a symlink or Windows junction/reparse point."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    file_attrs = getattr(st, "st_file_attributes", 0)
    return bool(file_attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def canonicalize_approved_directory(raw_path: str) -> Path:
    """Resolve an approved directory path and ensure it exists and is a directory."""
    candidate = raw_path.strip()
    if not candidate:
        raise TerminalSecurityError("Directory path cannot be empty")
    if ".." in Path(candidate).parts:
        raise TerminalSecurityError("Path traversal ('..') is not permitted")
    resolved = Path(os.path.realpath(candidate))
    if not resolved.exists() or not resolved.is_dir():
        raise TerminalSecurityError("Directory does not exist or is not accessible")
    return resolved


def validate_working_directory(
    target_path: str,
    approved_dirs: Iterable[str],
) -> Path:
    """Validate that target_path exists, has no escaping symlinks/junctions, and is inside approved_dirs."""
    raw = target_path.strip()
    if not raw:
        raise TerminalSecurityError("Working directory is required")

    target_obj = Path(raw)
    if ".." in target_obj.parts:
        raise TerminalSecurityError("Path traversal ('..') is rejected")

    target_real = Path(os.path.realpath(target_obj))
    if not target_real.exists() or not target_real.is_dir():
        raise TerminalSecurityError("Working directory does not exist or is not accessible")

    approved_reals: list[Path] = []
    for d in approved_dirs:
        try:
            d_real = Path(os.path.realpath(d))
            if d_real.exists() and d_real.is_dir():
                approved_reals.append(d_real)
        except OSError:
            continue

    matched_root: Path | None = None
    for root in approved_reals:
        try:
            if os.path.commonpath([str(root), str(target_real)]) == str(root):
                matched_root = root
                break
        except ValueError:
            continue

    if matched_root is None:
        raise TerminalSecurityError("Working directory is outside approved directories")

    # Reject symlinks or Windows junctions along the path that escape matched_root
    cur = target_obj
    while True:
        if _has_reparse_point(cur):
            link_real = Path(os.path.realpath(cur))
            try:
                in_root = os.path.commonpath([str(matched_root), str(link_real)]) == str(matched_root)
            except ValueError:
                in_root = False
            if not in_root:
                raise TerminalSecurityError(
                    "Symlink or junction escaping approved directory is rejected"
                )
        parent = cur.parent
        if parent == cur:
            break
        cur = parent

    return target_real


def parse_and_validate_command(command_text: str) -> ParsedCommand:
    """Validate a single-line or multiline PowerShell command and classify OS-critical risk."""
    cmd = command_text.replace("\r\n", "\n").strip()
    if not cmd:
        raise TerminalSecurityError("Command cannot be empty")
    if len(cmd) > MAX_COMMAND_LENGTH:
        raise TerminalSecurityError(f"Command exceeds {MAX_COMMAND_LENGTH} character limit")

    for ch in BLOCKED_CONTROL_CHARS:
        if ch in cmd:
            raise TerminalSecurityError("Null bytes are not permitted in commands")

    # Parse first non-empty line for single-command helpers like `cd`
    first_line = next((ln.strip() for ln in cmd.splitlines() if ln.strip()), cmd)
    try:
        tokens = shlex.split(first_line, posix=(os.name != "nt"))
    except ValueError:
        tokens = first_line.split()

    if not tokens:
        raise TerminalSecurityError("Command cannot be empty")

    cleaned_tokens = [
        t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in ('"', "'") else t
        for t in tokens
    ]
    exe = cleaned_tokens[0]
    args = cleaned_tokens[1:]

    # Scan all lines/statements for OS-critical commands
    is_high_risk = False
    risk_reason: str | None = None
    for raw_line in cmd.splitlines():
        for stmt in raw_line.split(";"):
            s = stmt.strip()
            if not s:
                continue
            try:
                st_toks = shlex.split(s, posix=(os.name != "nt"))
            except ValueError:
                st_toks = s.split()
            if not st_toks:
                continue
            base = Path(st_toks[0].strip('"\'')).stem.lower()
            if base in HIGH_RISK_COMMANDS:
                is_high_risk = True
                risk_reason = (
                    f"Command '{base}' can modify core OS/system configuration or reboot the PC. "
                    "Confirm only if you trust this exact command."
                )
                break
        if is_high_risk:
            break

    is_single_line = "\n" not in cmd and ";" not in cmd
    return ParsedCommand(
        executable=exe,
        args=args if is_single_line else [],
        raw_command=cmd,
        is_builtin=(os.name == "nt"),
        is_high_risk=is_high_risk,
        risk_reason=risk_reason,
    )


def extract_delete_targets(command_text: str, working_dir: Path) -> list[Path]:
    """Identify candidate file/directory targets for rm/del/Remove-Item statements."""
    targets: list[Path] = []
    seen: set[str] = set()
    for raw_line in command_text.replace("\r\n", "\n").splitlines():
        for stmt in raw_line.split(";"):
            s = stmt.strip()
            if not s:
                continue
            try:
                tokens = shlex.split(s, posix=(os.name != "nt"))
            except ValueError:
                tokens = s.split()
            if not tokens:
                continue
            cmd_name = Path(tokens[0].strip('"\'')).stem.lower()
            if cmd_name not in DELETE_COMMANDS:
                continue
            for tok in tokens[1:]:
                cleaned = tok.strip().strip('"\'')
                if not cleaned or cleaned.startswith("-"):
                    continue
                if cleaned.startswith("/") and len(cleaned) <= 3:
                    continue
                cand = Path(cleaned) if Path(cleaned).is_absolute() else (working_dir / cleaned)
                key = str(cand)
                if key not in seen:
                    seen.add(key)
                    targets.append(cand)
    return targets


def _path_size_bytes(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
            if total > MAX_DELETE_BACKUP_BYTES:
                return total
    return total


def backup_delete_targets(targets: list[Path], command_id: str) -> list[tuple[str, str]]:
    """Copy existing delete targets into deleted_backups before removal (capped at 50 MB)."""
    backed_up: list[tuple[str, str]] = []
    if not targets:
        return backed_up

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M-%S")
    dest_root = default_data_dir() / "deleted_backups" / f"{stamp}_{command_id[:8]}"
    total_bytes = 0

    for target in targets:
        if not target.exists():
            continue
        size = _path_size_bytes(target)
        if total_bytes + size > MAX_DELETE_BACKUP_BYTES:
            continue
        dest_root.mkdir(parents=True, exist_ok=True)
        dest = dest_root / target.name
        # Avoid overwriting if two targets share the same basename
        idx = 1
        while dest.exists():
            dest = dest_root / f"{target.stem}_{idx}{target.suffix}"
            idx += 1
        try:
            if target.is_dir():
                shutil.copytree(target, dest, symlinks=True)
            else:
                shutil.copy2(target, dest)
            total_bytes += size
            backed_up.append((str(target), str(dest)))
        except OSError:
            continue
    return backed_up
