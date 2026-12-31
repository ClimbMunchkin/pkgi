#!/usr/bin/env python3
"""Сбор информации о пакете из apt/snap/flatpak."""
import subprocess
import shutil
from dataclasses import dataclass
from typing import Optional

@dataclass
class PkgEntry:
    source: str          # APT | SNAP | FLATPAK
    status: str          # installed | available | similar
    pkg_id: str          # имя пакета / ID
    version: str
    install_cmd: list[str]
    remove_cmd: Optional[list[str]] = None
    note: str = ""       # подсказка (transitional и т.п.)

def _run(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return ""

def is_transitional_apt(pkg: str) -> bool:
    out = _run(["apt-cache", "show", pkg])
    for line in out.splitlines():
        low = line.lower()
        if low.startswith("section:") and ("oldlibs" in low or "metapackages" in low):
            return True
        if low.startswith("description-en:") and "transitional" in low:
            return True
    return False

def _apt_installed(pkg: str) -> bool:
    return "install ok installed" in _run(["dpkg-query", "-W", "-f=${Status}", pkg]).strip()

def _apt_version(pkg: str, installed: bool) -> str:
    if installed:
        return _run(["dpkg-query", "-W", "-f=${Version}", pkg]).strip()
    for line in _run(["apt-cache", "policy", pkg]).splitlines():
        if line.strip().startswith("Candidate:"):
            return line.split(":", 1)[1].strip()
    return ""

# --- APT ---
def check_apt_exact(name: str) -> list[PkgEntry]:
    out: list[PkgEntry] = []
    if _apt_installed(name):
        ver = _apt_version(name, True)
        note = ""
        if is_transitional_apt(name):
            ver += " (transitional)"
            note = "transitional"
        out.append(PkgEntry("APT", "installed", name, ver,
                            ["sudo", "apt", "install", "-y", name],
                            ["sudo", "apt", "remove", "-y", name],
                            note=note))
        return out
    if _run(["apt-cache", "show", name]).strip():
        ver = _apt_version(name, False)
        out.append(PkgEntry("APT", "available", name, ver,
                            ["sudo", "apt", "install", "-y", name], None))
    return out

def check_apt_similar(name: str, limit: int = 5) -> list[PkgEntry]:
    if len(name) < 3:
        return []
    out: list[PkgEntry] = []
    pkgs = [p for p in _run(["apt-cache", "pkgnames"]).splitlines()
            if name.lower() in p.lower() and p != name][:limit]
    for pkg in pkgs:
        installed = _apt_installed(pkg)
        ver = _apt_version(pkg, installed)
        if installed:
            note = ""
            if is_transitional_apt(pkg):
                ver += " (transitional)"
                note = "transitional"
            out.append(PkgEntry("APT", "installed", pkg, ver,
                                ["sudo", "apt", "install", "-y", pkg],
                                ["sudo", "apt", "remove", "-y", pkg],
                                note=note))
        else:
            out.append(PkgEntry("APT", "similar", pkg, ver,
                                ["sudo", "apt", "install", "-y", pkg], None))
    return out

# --- Snap ---
def check_snap_exact(name: str) -> list[PkgEntry]:
    if not shutil.which("snap"):
        return []
    out: list[PkgEntry] = []
    installed_names = set()
    for line in _run(["snap", "list"]).splitlines()[1:]:
        parts = line.split()
        if parts:
            installed_names.add(parts[0])
    if name in installed_names:
        ver = ""
        for line in _run(["snap", "list", name]).splitlines()[1:]:
            parts = line.split()
            if parts and parts[0] == name:
                ver = parts[1] if len(parts) > 1 else ""
                break
        out.append(PkgEntry("SNAP", "installed", name, ver,
                            ["sudo", "snap", "install", name],
                            ["sudo", "snap", "remove", name]))
        return out
    if len(name) < 3:
        return out
    for line in _run(["snap", "find", name]).splitlines()[1:]:
        parts = line.split()
        if not parts:
            continue
        pkg, ver = parts[0], parts[1] if len(parts) > 1 else ""
        if pkg == name:
            out.append(PkgEntry("SNAP", "available", pkg, ver,
                                ["sudo", "snap", "install", pkg], None))
            break
    return out

def check_snap_similar(name: str, limit: int = 5) -> list[PkgEntry]:
    if not shutil.which("snap") or len(name) < 3:
        return []
    out: list[PkgEntry] = []
    installed_names = set()
    for line in _run(["snap", "list"]).splitlines()[1:]:
        parts = line.split()
        if parts:
            installed_names.add(parts[0])
    for line in _run(["snap", "find", name]).splitlines()[1:]:
        parts = line.split()
        if not parts:
            continue
        pkg, ver = parts[0], parts[1] if len(parts) > 1 else ""
        if pkg == name:
            continue
        if pkg in installed_names:
            out.append(PkgEntry("SNAP", "installed", pkg, ver,
                                ["sudo", "snap", "install", pkg],
                                ["sudo", "snap", "remove", pkg]))
        else:
            out.append(PkgEntry("SNAP", "similar", pkg, ver,
                                ["sudo", "snap", "install", pkg], None))
        if len(out) >= limit:
            break
    return out

# --- Flatpak ---
def _flatpak_installed() -> dict[str, str]:
    res: dict[str, str] = {}
    for line in _run(["flatpak", "list", "--app",
                      "--columns=application,version"]).splitlines():
        if "\t" not in line:
            continue
        app, ver = line.split("\t", 1)
        res[app] = ver
    return res

def check_flatpak_exact(name: str) -> list[PkgEntry]:
    if not shutil.which("flatpak"):
        return []
    out: list[PkgEntry] = []
    low = name.lower()
    installed = _flatpak_installed()
    for app, ver in installed.items():
        last = app.split(".")[-1].lower()
        if app.lower() == low or last == low:
            out.append(PkgEntry("FLATPAK", "installed", app, ver,
                                ["flatpak", "install", "-y", "--noninteractive", app],
                                ["flatpak", "uninstall", "-y", "--noninteractive", app]))
    if out:
        return out
    if len(name) < 3:
        return out
    for line in _run(["flatpak", "search", name,
                      "--columns=application,version"]).splitlines():
        if "\t" not in line:
            continue
        app, ver = line.split("\t", 1)
        last = app.split(".")[-1].lower()
        if app.lower() == low or last == low:
            out.append(PkgEntry("FLATPAK", "available", app, ver,
                                ["flatpak", "install", "-y", "--noninteractive", app], None))
    return out

def check_flatpak_similar(name: str, limit: int = 5) -> list[PkgEntry]:
    if not shutil.which("flatpak") or len(name) < 3:
        return []
    out: list[PkgEntry] = []
    low = name.lower()
    installed = _flatpak_installed()
    for line in _run(["flatpak", "search", name,
                      "--columns=application,version"]).splitlines():
        if "\t" not in line:
            continue
        app, ver = line.split("\t", 1)
        last = app.split(".")[-1].lower()
        if last == low:
            continue
        if low not in app.lower():
            continue
        if app in installed:
            out.append(PkgEntry("FLATPAK", "installed", app,
                                installed[app],
                                ["flatpak", "install", "-y", "--noninteractive", app],
                                ["flatpak", "uninstall", "-y", "--noninteractive", app]))
        else:
            out.append(PkgEntry("FLATPAK", "similar", app, ver,
                                ["flatpak", "install", "-y", "--noninteractive", app], None))
        if len(out) >= limit:
            break
    return out

def collect_exact(name: str, progress=None, should_stop=None) -> list[PkgEntry]:
    """Только точные совпадения (installed/available).
    should_stop — необязательный колбэк; если вернёт True, цикл прервётся."""
    rows: list[PkgEntry] = []
    for label, fn in (
        ("APT", check_apt_exact),
        ("SNAP", check_snap_exact),
        ("FLATPAK", check_flatpak_exact),
    ):
        if should_stop and should_stop():
            return rows
        if progress:
            progress(label, None, "exact")
        res = fn(name)
        rows.extend(res)
        if progress:
            progress(label, len(res), "exact")
        if should_stop and should_stop():
            return rows
    return rows

def collect_similar(name: str, limit: int = 5, progress=None, should_stop=None) -> list[PkgEntry]:
    """Похожие пакеты (similar + installed, если похожий уже стоит)."""
    rows: list[PkgEntry] = []
    for label, fn in (
        ("APT", check_apt_similar),
        ("SNAP", check_snap_similar),
        ("FLATPAK", check_flatpak_similar),
    ):
        if should_stop and should_stop():
            return rows
        if progress:
            progress(label, None, "similar")
        res = fn(name, limit)
        rows.extend(res)
        if progress:
            progress(label, len(res), "similar")
        if should_stop and should_stop():
            return rows
    return rows