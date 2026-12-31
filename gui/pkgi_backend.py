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

def check_apt(name: str, limit: int = 5) -> list[PkgEntry]:
    out: list[PkgEntry] = []
    # установлен?
    if _apt_installed(name):
        ver = _apt_version(name, True)
        note = ""
        if is_transitional_apt(name):
            ver += " (transitional)"
            note = "transitional"
        out.append(PkgEntry("APT", "installed", name, ver,
                            ["sudo", "apt", "install", name],
                            ["sudo", "apt", "remove", name],
                            note=note))
        return out
    # доступен?
    if _run(["apt-cache", "show", name]).strip():
        ver = _apt_version(name, False)
        out.append(PkgEntry("APT", "available", name, ver,
                            ["sudo", "apt", "install", name], None))
        return out
    # похожие
    if len(name) < 3:
        return out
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
                                ["sudo", "apt", "install", pkg],
                                ["sudo", "apt", "remove", pkg],
                                note=note))
        else:
            out.append(PkgEntry("APT", "similar", pkg, ver,
                                ["sudo", "apt", "install", pkg], None))
    return out

def check_snap(name: str, limit: int = 5) -> list[PkgEntry]:
    if not shutil.which("snap"):
        return []
    out: list[PkgEntry] = []
    installed_names = set()
    for line in _run(["snap", "list"]).splitlines()[1:]:
        parts = line.split()
        if parts:
            installed_names.add(parts[0])
    # точное установленное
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
    found = _run(["snap", "find", name]).splitlines()[1:]
    for line in found[:limit]:
        parts = line.split()
        if not parts:
            continue
        pkg, ver = parts[0], parts[1] if len(parts) > 1 else ""
        if pkg in installed_names:
            out.append(PkgEntry("SNAP", "installed", pkg, ver,
                                ["sudo", "snap", "install", pkg],
                                ["sudo", "snap", "remove", pkg]))
        elif pkg == name:
            out.append(PkgEntry("SNAP", "available", pkg, ver,
                                ["sudo", "snap", "install", pkg], None))
        else:
            out.append(PkgEntry("SNAP", "similar", pkg, ver,
                                ["sudo", "snap", "install", pkg], None))
    return out

def check_flatpak(name: str, limit: int = 5) -> list[PkgEntry]:
    if not shutil.which("flatpak"):
        return []
    out: list[PkgEntry] = []
    low = name.lower()
    installed_apps = {}
    for line in _run(["flatpak", "list", "--app",
                      "--columns=application,version"]).splitlines():
        if "\t" not in line:
            continue
        app, ver = line.split("\t", 1)
        installed_apps[app] = ver
    # точное установленное
    for app, ver in installed_apps.items():
        last = app.split(".")[-1].lower()
        if app.lower() == low or last == low:
            out.append(PkgEntry("FLATPAK", "installed", app, ver,
                                ["flatpak", "install", app],
                                ["flatpak", "uninstall", app]))
    if out:
        return out
    if len(name) < 3:
        return out
    found = _run(["flatpak", "search", name,
                  "--columns=application,version"]).splitlines()[:limit]
    for line in found:
        if "\t" not in line:
            continue
        app, ver = line.split("\t", 1)
        if low not in app.lower():
            continue
        if app in installed_apps:
            out.append(PkgEntry("FLATPAK", "installed", app,
                                installed_apps[app],
                                ["flatpak", "install", app],
                                ["flatpak", "uninstall", app]))
            continue
        last = app.split(".")[-1].lower()
        status = "available" if last == low else "similar"
        out.append(PkgEntry("FLATPAK", status, app, ver,
                            ["flatpak", "install", app], None))
    return out

def collect(name: str, limit: int = 5, progress=None) -> list[PkgEntry]:
    """progress(src, found_count) — необязательный колбэк для спиннера."""
    rows: list[PkgEntry] = []
    for label, fn in (("APT", check_apt), ("SNAP", check_snap), ("FLATPAK", check_flatpak)):
        if progress:
            progress(label, None)
        res = fn(name, limit)
        rows.extend(res)
        if progress:
            progress(label, len(res))
    return rows