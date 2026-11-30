# -*- coding: utf-8 -*-
"""讀取遊戲平台與捷徑資料。全部為唯讀，不會啟動平台或修改設定。"""
import glob
import json
import os
import re
import subprocess
import time
import winreg

NO_WINDOW = 0x08000000
STEAM_SKIP = re.compile(r"Steamworks Common|Steam Linux Runtime|Proton ", re.I)
SHORTCUT_SKIP = re.compile(r"unins|uninstall|卸载|卸載|移除|help|帮助|說明|readme|manual|website|官网|官網|修复|修復|license", re.I)


# ================================================================ Steam
def steam_root():
    for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
                      (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam")):
        try:
            with winreg.OpenKey(hive, key) as k:
                for field in ("SteamPath", "InstallPath"):
                    try:
                        value = winreg.QueryValueEx(k, field)[0]
                        if value and os.path.isdir(value):
                            return os.path.normpath(value)
                    except OSError:
                        pass
        except OSError:
            pass
    return ""


def _vdf_value(text, field):
    m = re.search(rf'"{field}"\s+"([^"]*)"', text, re.I)
    return m.group(1) if m else ""


def _read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _steam_cached_icon(root, appid):
    """Steam 用 40 位雜湊命名的小圖示就是遊戲圖示。"""
    folder = os.path.join(root, "appcache", "librarycache", appid)
    hits = [p for p in glob.glob(os.path.join(glob.escape(folder), "*.jpg"))
            if re.fullmatch(r"[0-9a-f]{40}\.jpg", os.path.basename(p))]
    if hits:
        return hits[0]
    for name in ("library_600x900.jpg", "header.jpg", "library_header.jpg"):
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            return path
    return ""


def read_steam():
    root = steam_root()
    if not root:
        return []
    text = _read_text(os.path.join(root, "steamapps", "libraryfolders.vdf"))
    libraries = [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', text)] or [root]
    games, seen = [], set()
    for library in libraries:
        for manifest in glob.glob(os.path.join(glob.escape(library), "steamapps", "appmanifest_*.acf")):
            acf = _read_text(manifest)
            appid, name = _vdf_value(acf, "appid"), _vdf_value(acf, "name")
            if not appid or appid in seen or STEAM_SKIP.search(name):
                continue
            seen.add(appid)
            try:
                state = int(_vdf_value(acf, "StateFlags") or 0)
            except ValueError:
                state = 0
            build, target = _vdf_value(acf, "buildid"), _vdf_value(acf, "TargetBuildID")
            updated = _vdf_value(acf, "LastUpdated")
            games.append({
                "appid": appid, "name": name, "build": build,
                "target": target if target and target != "0" else "",
                "needs_update": bool(state & 2) or bool(target and target != "0" and target != build),
                "updated": time.strftime("%Y-%m-%d", time.localtime(int(updated))) if updated.isdigit() else "",
                "path": os.path.join(library, "steamapps", "common", _vdf_value(acf, "installdir")),
                "icon": _steam_cached_icon(root, appid),
            })
    return games


def game_version(folder, name_exe, read_file_version):
    """讀取遊戲自身版本。Unity/Unreal 的 exe 版本是引擎版本，不能當成遊戲版本。"""
    for rel in ("launcher-settings.json", os.path.join("launcher", "launcher-settings.json")):
        try:
            with open(os.path.join(folder, rel), encoding="utf-8-sig") as f:
                data = json.load(f)
            value = data.get("rawVersion") or data.get("version")
            m = re.search(r"\d+(?:\.\d+)+", str(value or ""))
            if m:
                return m.group()
        except (OSError, ValueError, AttributeError):
            pass
    engine = os.path.isfile(os.path.join(folder, "UnityPlayer.dll")) or os.path.isdir(os.path.join(folder, "Engine")) \
        or bool(glob.glob(os.path.join(glob.escape(folder), "*_Data")))
    if engine or not name_exe:
        return ""
    m = re.match(r"\d+(?:\.\d+)+", read_file_version(name_exe) or "")
    return m.group() if m and not re.fullmatch(r"1(\.0)+", m.group()) else ""


# ================================================================ Epic
def read_epic():
    games = []
    folder = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "Epic", "EpicGamesLauncher", "Data", "Manifests")
    for manifest in glob.glob(os.path.join(glob.escape(folder), "*.item")):
        try:
            with open(manifest, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        launch = d.get("LaunchExecutable") or ""
        location = d.get("InstallLocation") or ""
        if not launch or not location or not d.get("DisplayName"):  # 沒有啟動檔的是 DLC
            continue
        raw = str(d.get("AppVersionString") or "")
        m = re.search(r"(?:release[_-]v?|^v?)(\d+(?:\.\d+)+)", raw, re.I)
        games.append({"id": str(d.get("AppName") or d["DisplayName"]), "name": d["DisplayName"], "version": m.group(1) if m else raw[:32],
                      "path": os.path.normpath(location), "exe": os.path.normpath(os.path.join(location, launch))})
    return games


# ================================================================ 捷徑
def read_shortcuts():
    roots = [os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
             os.path.join(os.environ.get("ProgramData", ""), r"Microsoft\Windows\Start Menu\Programs"),
             os.path.join(os.environ.get("USERPROFILE", ""), "Desktop"),
             os.path.join(os.environ.get("PUBLIC", ""), "Desktop")]
    paths = ",".join("'" + r.replace("'", "''") + "'" for r in roots if r and os.path.isdir(r))
    out = []
    if paths:
        script = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;$s=New-Object -ComObject WScript.Shell;"
                  f"Get-ChildItem -LiteralPath {paths} -Recurse -Filter *.lnk -File -ErrorAction SilentlyContinue | "
                  "ForEach-Object { try { $l=$s.CreateShortcut($_.FullName); "
                  "[pscustomobject]@{n=$_.BaseName;t=$l.TargetPath;i=$l.IconLocation} } catch {} } | ConvertTo-Json -Compress")
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                               timeout=45, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
            data = json.loads(r.stdout.decode("utf-8-sig", "replace") or "[]")
            out = [data] if isinstance(data, dict) else data
        except (OSError, ValueError, subprocess.SubprocessError):
            out = []
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        for path in glob.glob(os.path.join(glob.escape(root), "**", "*.url"), recursive=True):
            text = _read_text(path)
            icon = re.search(r"^IconFile=(.+)$", text, re.M)
            index = re.search(r"^IconIndex=(-?\d+)", text, re.M)
            if icon:
                out.append({"n": os.path.splitext(os.path.basename(path))[0], "t": "",
                            "i": f"{icon.group(1).strip()},{index.group(1) if index else 0}"})
    return [s for s in out if s.get("n") and not SHORTCUT_SKIP.search(s["n"])]


def match_shortcut(shortcuts, key):
    """完全相同優先，其次才接受明顯包含軟體名稱的捷徑。"""
    if len(key) < 2:
        return None, False
    exact = shortcuts.get(key)
    if exact:
        return exact, True
    if len(key) >= 4:
        hits = [(k, s) for k, s in shortcuts.items() if len(k) >= 4 and (key in k or k in key)]
        if hits:
            return min(hits, key=lambda h: abs(len(h[0]) - len(key)))[1], False
    return None, False
