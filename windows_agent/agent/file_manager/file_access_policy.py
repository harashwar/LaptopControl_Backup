"""Strict filesystem access policy, canonical path validation, and protected directory guards."""

from __future__ import annotations

import os
import stat
from pathlib import Path, PurePosixPath
from typing import Optional

from agent.config import default_data_dir

INVALID_WINDOWS_CHARS = set('<>:"|?*\x00')
RESERVED_WINDOWS_NAMES = frozenset(
    {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)

# Protected Windows system & credential directories that must never be approved or traversed.
_PROTECTED_DIR_NAMES = frozenset(
    {
        "$recycle.bin",
        "system volume information",
        "recovery",
        "perflogs",
    }
)

_SENSITIVE_SEGMENT_NAMES = frozenset(
    {
        ".ssh",
        ".gnupg",
        ".aws",
        ".azure",
        ".kube",
        "laptopcontrol",
    }
)


class FileSecurityError(Exception):
    """Raised when a path or file operation violates filesystem security policy."""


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


def _protected_system_roots() -> list[Path]:
    roots: list[Path] = []
    for env_var in ("WINDIR", "SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
        val = os.environ.get(env_var)
        if val:
            try:
                roots.append(Path(os.path.realpath(val)))
            except OSError:
                pass
    # Also block LaptopControl's own data directory (contains SQLite DB, pairing keys, backups).
    try:
        roots.append(Path(os.path.realpath(default_data_dir())))
    except OSError:
        pass
    return roots


def is_protected_path(resolved_path: Path) -> bool:
    """Check whether resolved_path is inside a protected Windows system or credential directory."""
    norm = Path(os.path.normcase(str(resolved_path)))
    for sys_root in _protected_system_roots():
        sys_norm = Path(os.path.normcase(str(sys_root)))
        if norm == sys_norm or sys_norm in norm.parents:
            return True

    # Block drive roots directly (e.g. approving C:\ itself)
    if norm == Path(norm.anchor):
        return True

    parts_lower = [p.lower() for p in norm.parts]
    for seg in parts_lower:
        if seg in _PROTECTED_DIR_NAMES or seg in _SENSITIVE_SEGMENT_NAMES:
            return True
    return False


def validate_single_name(name: str) -> str:
    """Validate a single file or folder name (no slashes, traversal, or reserved Windows names)."""
    cleaned = name.strip()
    if not cleaned:
        raise FileSecurityError("Name cannot be empty")
    if "/" in cleaned or "\\" in cleaned:
        raise FileSecurityError("Name cannot contain path separators")
    if cleaned in (".", ".."):
        raise FileSecurityError("Traversal segments are not permitted")
    if any(ch in INVALID_WINDOWS_CHARS or ord(ch) < 32 for ch in cleaned):
        raise FileSecurityError("Name contains invalid characters")
    if cleaned.endswith(".") or cleaned.endswith(" "):
        raise FileSecurityError("Name cannot end with a dot or space")
    stem = cleaned.split(".")[0].upper()
    if stem in RESERVED_WINDOWS_NAMES:
        raise FileSecurityError(f"Reserved Windows name '{cleaned}' is not permitted")
    return cleaned


def normalize_rel_path(rel_path: str) -> str:
    """Normalize a client-supplied POSIX-style relative path, rejecting traversal or drive prefixes."""
    raw = (rel_path or "").strip().replace("\\", "/")
    if not raw or raw == "/":
        return ""
    if raw.startswith("/") or (len(raw) >= 2 and raw[1] == ":"):
        raise FileSecurityError("Absolute paths are not permitted")
    parts = [p for p in raw.split("/") if p != ""]
    validated_parts: list[str] = []
    for part in parts:
        validated_parts.append(validate_single_name(part))
    return str(PurePosixPath(*validated_parts)) if validated_parts else ""


class FileAccessPolicy:
    """Validates approved root directories and resolves (root_id, rel_path) safely."""

    @staticmethod
    def validate_new_root(raw_path: str) -> Path:
        """Validate a Windows-selected directory before registering it as an approved root."""
        candidate = (raw_path or "").strip()
        if not candidate:
            raise FileSecurityError("Directory path cannot be empty")
        if ".." in Path(candidate).parts:
            raise FileSecurityError("Path traversal ('..') is not permitted")
        if _has_reparse_point(Path(candidate)):
            raise FileSecurityError("Symlink or junction roots are not permitted")
        resolved = Path(os.path.realpath(candidate))
        if not resolved.exists() or not resolved.is_dir():
            raise FileSecurityError("Selected directory does not exist or is not accessible")
        if is_protected_path(resolved):
            raise FileSecurityError("Protected system or credential directories cannot be approved")
        return resolved

    @staticmethod
    def resolve_path(
        root_path: str,
        rel_path: str = "",
        *,
        must_exist: bool = True,
        allow_root: bool = True,
    ) -> tuple[Path, str]:
        """Resolve (root_path, rel_path) to a canonical Path inside root_path, preventing escapes."""
        root_real = Path(os.path.realpath(root_path))
        if not root_real.exists() or not root_real.is_dir():
            raise FileSecurityError("Approved root directory is no longer accessible")

        norm_rel = normalize_rel_path(rel_path)
        if not norm_rel:
            if not allow_root:
                raise FileSecurityError("Operation cannot target the approved root directory itself")
            return root_real, ""

        candidate = root_real.joinpath(*norm_rel.split("/"))

        # Check every existing segment along the path for symlink/junction escapes
        probe = root_real
        for segment in norm_rel.split("/"):
            probe = probe / segment
            if probe.exists() and _has_reparse_point(probe):
                real_probe = Path(os.path.realpath(probe))
                if not FileAccessPolicy._is_within(real_probe, root_real):
                    raise FileSecurityError("Symbolic link or junction escapes approved directory")

        resolved = Path(os.path.realpath(candidate))
        if not FileAccessPolicy._is_within(resolved, root_real):
            raise FileSecurityError("Resolved path escapes approved directory")
        if is_protected_path(resolved):
            raise FileSecurityError("Access to protected directory is denied")
        if must_exist and not resolved.exists():
            raise FileSecurityError("Target file or folder does not exist")
        return resolved, norm_rel

    @staticmethod
    def _is_within(child: Path, parent: Path) -> bool:
        child_norm = Path(os.path.normcase(str(child)))
        parent_norm = Path(os.path.normcase(str(parent)))
        return child_norm == parent_norm or parent_norm in child_norm.parents
