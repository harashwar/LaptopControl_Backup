"""Safe Windows application discovery via Start Menu shortcuts, Registry, and known apps."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional

from agent.apps.adapter import PROTECTED_SYSTEM_EXECUTABLES

if os.name == "nt":
    import winreg
else:  # pragma: no cover - non-Windows fallback
    winreg = None  # type: ignore[assignment]


@dataclass(frozen=True)
class DiscoveredApp:
    """Normalized discovered application entry."""

    app_id: str
    adapter_type: str
    display_name: str
    executable_path: str
    launch_args: str
    source: str
    publisher: Optional[str] = None
    version: Optional[str] = None
    is_available: bool = True


_SKIP_NAME_PATTERNS = re.compile(
    r"(uninstall|unins\d+|setup|installer|updater|update|repair|readme|help|documentation|manual|license|release notes)",
    re.IGNORECASE,
)

_SKIP_EXE_NAMES = frozenset(
    {
        "unins000.exe",
        "uninstall.exe",
        "setup.exe",
        "msiexec.exe",
        "cmd.exe",
        "powershell.exe",
        "pwsh.exe",
        "conhost.exe",
        "regedit.exe",
        "taskmgr.exe",
    }
) | PROTECTED_SYSTEM_EXECUTABLES


def compute_stable_app_id(executable_path: str) -> str:
    """Return a deterministic 16-char hex ID from the normalized executable path."""
    norm = os.path.normcase(os.path.abspath(executable_path))
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def infer_adapter_type(display_name: str, executable_path: str) -> str:
    """Classify discovered app into a Phase 2+ adapter_type hint."""
    name_low = display_name.lower()
    exe_low = os.path.basename(executable_path).lower()

    if "antigravity" in name_low or "antigravity" in exe_low:
        return "antigravity"
    if "visual studio code" in name_low or exe_low in {"code.exe", "code - insiders.exe"}:
        return "vscode"
    if "windows terminal" in name_low or exe_low in {"wt.exe", "windowsterminal.exe"}:
        return "terminal"
    if exe_low in {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe"} or any(
        b in name_low for b in ("google chrome", "microsoft edge", "firefox", "brave")
    ):
        return "browser"
    return "generic_windows"


def _is_valid_app_exe(exe_path: str, display_name: str) -> bool:
    if not exe_path:
        return False
    norm = os.path.abspath(exe_path)
    base = os.path.basename(norm).lower()
    if not base.endswith(".exe"):
        return False
    if base in _SKIP_EXE_NAMES:
        return False
    if _SKIP_NAME_PATTERNS.search(display_name):
        return False
    if not os.path.isfile(norm):
        return False
    return True


def _resolve_lnk_batch_windows(lnk_paths: list[Path]) -> list[dict[str, str]]:
    """Resolve .lnk shortcut metadata in one PowerShell WScript.Shell invocation."""
    if not lnk_paths or os.name != "nt":
        return []
    paths_json = json.dumps([str(p) for p in lnk_paths])
    ps_script = (
        "$sh = New-Object -ComObject WScript.Shell; "
        f"$items = ConvertFrom-Json '{paths_json.replace(chr(39), chr(39)*2)}'; "
        "$out = foreach ($p in $items) { "
        "  try { "
        "    $sc = $sh.CreateShortcut($p); "
        "    [PSCustomObject]@{ lnk=$p; target=$sc.TargetPath; args=$sc.Arguments } "
        "  } catch {} "
        "}; "
        "$out | ConvertTo-Json -Compress"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        raw = (proc.stdout or "").strip()
        if not raw:
            return []
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return [parsed]
        if isinstance(parsed, list):
            return [x for x in parsed if isinstance(x, dict)]
    except Exception:
        return []
    return []


def discover_start_menu_apps(
    start_menu_dirs: Optional[list[Path]] = None,
    lnk_resolver: Optional[Callable[[list[Path]], list[dict[str, str]]]] = None,
) -> list[DiscoveredApp]:
    """Discover desktop applications from Windows Start Menu .lnk shortcuts."""
    if start_menu_dirs is None:
        dirs: list[Path] = []
        appdata = os.environ.get("APPDATA")
        programdata = os.environ.get("ProgramData")
        if appdata:
            dirs.append(Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
        if programdata:
            dirs.append(Path(programdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
        start_menu_dirs = dirs

    lnk_files: list[Path] = []
    for root in start_menu_dirs:
        if root.is_dir():
            lnk_files.extend(root.rglob("*.lnk"))

    resolver = lnk_resolver or _resolve_lnk_batch_windows
    resolved = resolver(lnk_files)
    results: list[DiscoveredApp] = []
    for item in resolved:
        lnk_path = Path(item.get("lnk", ""))
        target = (item.get("target") or "").strip().strip('"')
        display_name = lnk_path.stem.strip()
        if not display_name or not _is_valid_app_exe(target, display_name):
            continue
        abs_exe = os.path.abspath(target)
        args_str = (item.get("args") or "").strip()
        args_list = args_str.split() if args_str else []
        results.append(
            DiscoveredApp(
                app_id=compute_stable_app_id(abs_exe),
                adapter_type=infer_adapter_type(display_name, abs_exe),
                display_name=display_name,
                executable_path=abs_exe,
                launch_args=json.dumps(args_list),
                source="start_menu",
            )
        )
    return results


def discover_registry_apps() -> list[DiscoveredApp]:
    """Discover installed desktop applications from Windows Uninstall registry keys."""
    if winreg is None:
        return []
    uninstall_paths = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    results: list[DiscoveredApp] = []
    for hive, subkey_path in uninstall_paths:
        try:
            with winreg.OpenKey(hive, subkey_path) as root_key:
                subkey_count = winreg.QueryInfoKey(root_key)[0]
                for idx in range(subkey_count):
                    try:
                        sub_name = winreg.EnumKey(root_key, idx)
                        with winreg.OpenKey(root_key, sub_name) as app_key:
                            display_name = _reg_str(app_key, "DisplayName")
                            if not display_name or _SKIP_NAME_PATTERNS.search(display_name):
                                continue
                            display_icon = _reg_str(app_key, "DisplayIcon") or ""
                            exe_candidate = display_icon.split(",")[0].strip().strip('"')
                            if not _is_valid_app_exe(exe_candidate, display_name):
                                continue
                            abs_exe = os.path.abspath(exe_candidate)
                            results.append(
                                DiscoveredApp(
                                    app_id=compute_stable_app_id(abs_exe),
                                    adapter_type=infer_adapter_type(display_name, abs_exe),
                                    display_name=display_name.strip(),
                                    executable_path=abs_exe,
                                    launch_args="[]",
                                    source="registry",
                                    publisher=_reg_str(app_key, "Publisher"),
                                    version=_reg_str(app_key, "DisplayVersion"),
                                )
                            )
                    except OSError:
                        continue
        except OSError:
            continue
    return results


def _reg_str(key: object, name: str) -> Optional[str]:
    if winreg is None:
        return None
    try:
        val, _ = winreg.QueryValueEx(key, name)  # type: ignore[arg-type]
        return str(val).strip() if val is not None else None
    except OSError:
        return None


def discover_known_apps() -> list[DiscoveredApp]:
    """Check well-known Phase 2 desktop applications at standard Windows paths."""
    local_app = Path(os.environ.get("LOCALAPPDATA", ""))
    prog_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    prog_x86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    win_dir = Path(os.environ.get("SystemRoot", r"C:\Windows"))

    candidates: list[tuple[str, list[Path]]] = [
        ("Notepad", [win_dir / "System32" / "notepad.exe"]),
        (
            "Visual Studio Code",
            [
                local_app / "Programs" / "Microsoft VS Code" / "Code.exe",
                prog_files / "Microsoft VS Code" / "Code.exe",
            ],
        ),
        (
            "Google Chrome",
            [
                prog_files / "Google" / "Chrome" / "Application" / "chrome.exe",
                prog_x86 / "Google" / "Chrome" / "Application" / "chrome.exe",
                local_app / "Google" / "Chrome" / "Application" / "chrome.exe",
            ],
        ),
        (
            "Microsoft Edge",
            [
                prog_x86 / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                prog_files / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            ],
        ),
        (
            "Antigravity",
            [
                local_app / "Programs" / "Antigravity" / "Antigravity.exe",
                prog_files / "Antigravity" / "Antigravity.exe",
            ],
        ),
        (
            "Windows Terminal",
            [
                local_app / "Microsoft" / "WindowsApps" / "wt.exe",
            ],
        ),
    ]

    results: list[DiscoveredApp] = []
    for display_name, paths in candidates:
        for p in paths:
            if p.is_file():
                abs_exe = os.path.abspath(str(p))
                results.append(
                    DiscoveredApp(
                        app_id=compute_stable_app_id(abs_exe),
                        adapter_type=infer_adapter_type(display_name, abs_exe),
                        display_name=display_name,
                        executable_path=abs_exe,
                        launch_args="[]",
                        source="known_app",
                    )
                )
                break
    return results


def deduplicate_apps(apps: Iterable[DiscoveredApp]) -> list[DiscoveredApp]:
    """Deduplicate discovered apps by stable app_id and normalized display name."""
    by_id: dict[str, DiscoveredApp] = {}
    seen_names: set[str] = set()
    for app in apps:
        if app.app_id in by_id:
            # Prefer metadata-rich registry entry if we already have start_menu/known_app
            existing = by_id[app.app_id]
            if (app.publisher or app.version) and not (existing.publisher or existing.version):
                by_id[app.app_id] = DiscoveredApp(
                    app_id=existing.app_id,
                    adapter_type=existing.adapter_type,
                    display_name=existing.display_name,
                    executable_path=existing.executable_path,
                    launch_args=existing.launch_args,
                    source=existing.source,
                    publisher=app.publisher,
                    version=app.version,
                    is_available=existing.is_available,
                )
            continue
        norm_name = app.display_name.strip().lower()
        if norm_name in seen_names:
            continue
        seen_names.add(norm_name)
        by_id[app.app_id] = app

    return sorted(by_id.values(), key=lambda a: a.display_name.lower())


def discover_all_applications(
    start_menu_dirs: Optional[list[Path]] = None,
    lnk_resolver: Optional[Callable[[list[Path]], list[dict[str, str]]]] = None,
    include_registry: bool = True,
) -> list[DiscoveredApp]:
    """Run all safe discovery sources and return a deduplicated list."""
    found: list[DiscoveredApp] = []
    found.extend(discover_known_apps())
    found.extend(discover_start_menu_apps(start_menu_dirs=start_menu_dirs, lnk_resolver=lnk_resolver))
    if include_registry:
        found.extend(discover_registry_apps())
    return deduplicate_apps(found)
