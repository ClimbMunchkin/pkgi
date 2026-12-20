#!/usr/bin/env python3
"""Сбор информации о пакете из apt/snap/flatpak."""
import subprocess
import shutil
from dataclasses import dataclass

@dataclass
class PkgEntry:
    source: str          # APT | SNAP | FLATPAK
    status: str          # installed | available | similar
    pkg_id: str          # имя пакета / ID
    version: str
    install_cmd: list[str]
    remove_cmd: list[str] | None

def _run(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return ""

def check_apt(name: str, limit: int = 5) -> list[PkgEntry]:
    out: list[PkgEntry] = []
    # установлен?
    status = _run(["dpkg-query", "-W", "-f=${Status}", name]).strip()
    if "install ok installed" in status:
        ver = _run(["dpkg-query", "-W", "-f=${Version}", name]).strip()
        out.append(PkgEntry("APT", "installed", name, ver,
                            ["sudo", "apt", "install", name],
                            ["sudo", "apt", "remove", name]))
        return out
    # доступен?
    if _run(["apt-cache", "show", name]).strip():
        ver = ""
        for line in _run(["apt-cache", "policy", name]).splitlines():
            if line.strip().startswith("Candidate:"):
                ver = line.split(":", 1)[1].strip()
                break
        out.append(PkgEntry("APT", "available", name, ver,
                            ["sudo", "apt", "install", name], None))
        return out
    # похожие
    if len(name) < 3:
        return out
    pkgs = [p for p in _run(["apt-cache", "pkgnames"]).splitlines()
            if name.lower() in p.lower() and p != name][:limit]
    for pkg in pkgs:
        ver = ""
        for line in _run(["apt-cache", "policy", pkg]).splitlines():
            if line.strip().startswith("Candidate:"):
                ver = line.split(":", 1)[1].strip()
                break
        out.append(PkgEntry("APT", "similar", pkg, ver,
                            ["sudo", "apt", "install", pkg], None))
    return out

def check_snap(name: str, limit: int = 5) -> list[PkgEntry]:
    if not shutil.which("snap"):
        return []
    out: list[PkgEntry] = []
    installed = _run(["snap", "list"]).splitlines()[1:]
    for line in installed:
        parts = line.split()
        if parts and parts[0] == name:
            ver = parts[1] if len(parts) > 1 else ""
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
        status = "available" if pkg == name else "similar"
        out.append(PkgEntry("SNAP", status, pkg, ver,
                            ["sudo", "snap", "install", pkg], None))
    return out

def check_flatpak(name: str, limit: int = 5) -> list[PkgEntry]:
    if not shutil.which("flatpak"):
        return []
    out: list[PkgEntry] = []
    low = name.lower()
    # установленные
    installed = _run(["flatpak", "list", "--app",
                      "--columns=application,version"]).splitlines()
    for line in installed:
        if "\t" not in line:
            continue
        app, ver = line.split("\t", 1)
        last = app.split(".")[-1].lower()
        if app.lower() == low or last == low:
            out.append(PkgEntry("FLATPAK", "installed", app, ver,
                                ["flatpak", "install", app],
                                ["flatpak", "uninstall", app]))
    if out:
        return out
    if len(name) < 3:
        return out
    # поиск
    found = _run(["flatpak", "search", name,
                  "--columns=application,version"]).splitlines()[:limit]
    for line in found:
        if "\t" not in line:
            continue
        app, ver = line.split("\t", 1)
        if low not in app.lower():
            continue
        last = app.split(".")[-1].lower()
        status = "available" if last == low else "similar"
        out.append(PkgEntry("FLATPAK", status, app, ver,
                            ["flatpak", "install", app], None))
    return out

def collect(name: str, limit: int = 5) -> list[PkgEntry]:
    rows: list[PkgEntry] = []
    for fn in (check_apt, check_snap, check_flatpak):
        rows.extend(fn(name, limit))
    return rows