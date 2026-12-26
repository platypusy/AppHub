# -*- coding: utf-8 -*-
"""AppHub 核心：盤點本機軟體、讀取版本、檢查更新、保存使用者設定。

本模組只讀取系統資訊；下載與安裝由 updater.py 負責。
"""
import base64
import concurrent.futures as futures
import ctypes
import gc
import hashlib
import html
import http.client
import ipaddress
import json
import os
import plistlib
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import winreg
import zipfile
from ctypes import wintypes

import glob
import icons
import sources

APP_VERSION = "1.8.0"
APP_REPO = "platypusy/AppHub"
SELF_ID = "__apphub__"

FROZEN = getattr(sys, "frozen", False)
APP_DIR = os.path.dirname(sys.executable) if FROZEN else os.path.dirname(os.path.abspath(__file__))
RES_DIR = getattr(sys, "_MEIPASS", APP_DIR)
DATA_PATH = os.path.join(APP_DIR, "apphub_data.json")
CATALOG_PATH = os.path.join(RES_DIR, "catalog.json")
LOCAL_CATALOG_PATH = os.path.join(APP_DIR, "catalog.local.json")  # 個人目錄，不進版本庫

NO_WINDOW = 0x08000000
CHECK_TTL = 6 * 3600
SCAN_TTL = 30 * 60
FALLBACK_CATEGORY = "其他"
DEFAULT_SETTINGS = {"language": "zh-Hant", "mode": "system", "palette": "paper", "accent": "",
                    "density": "comfortable", "font_scale": 100, "auto_check": True, "show_non_github": True,
                    "proxy_mode": "system", "proxy_url": "", "proxy_user": ""}
SETTING_CHOICES = {
    "language": {"system", "zh-Hant", "zh-Hans", "en", "ja", "fr", "ru"},
    "mode": {"system", "light", "dark"},
    "palette": {"paper", "slate", "forest", "sakura", "ocean", "graphite"},
    "density": {"comfortable", "compact"},
}

# Windows 執行環境與系統元件，不列入軟體清單
SKIP_REGISTRY = re.compile(
    r"Visual C\+\+|\.NET|Desktop Runtime|Windows Driver|Windows 11|电脑健康|Update Health|"
    r"Compatibility Fix|^照片$|XNA|Tools for Office|GameInput|Xbox Service|Microsoft Edge|"
    r"Microsoft OneDrive|Windows App Runtime|WindowsAppRuntime", re.I)
# 以下由 catalog.local.json 補充，公開版不內建任何個人軟體資料
SKIP_APPX = set()
APPX_NAMES = {}
CLASSIFY = []
ICON_ALIASES = {}


# ================================================================ 工具函式
def run(args, timeout=90):
    return subprocess.run(args, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL,
                          creationflags=NO_WINDOW)


def trim_memory():
    """提示 Windows 回收閒置實體記憶體工作集（視窗收起到托盤時降低系統佔用）。"""
    try:
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.SetProcessWorkingSetSize.argtypes = [wintypes.HANDLE, ctypes.c_size_t, ctypes.c_size_t]
        k32.SetProcessWorkingSetSize.restype = wintypes.BOOL
        k32.SetProcessWorkingSetSize(k32.GetCurrentProcess(), ctypes.c_size_t(-1), ctypes.c_size_t(-1))
    except Exception:
        pass


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def clean_name(name):
    """去掉顯示名稱裡的版本號與架構字樣。"""
    name = re.sub(r"\s+(?:版本\s*)?v?\d+(?:\.\d+)+\b.*$", "", name)
    name = re.sub(r"\s*\(\d+(?:\.\d+)+\)$", "", name).strip()
    return re.sub(r"\s+", " ", name)


def name_key(name):
    return re.sub(r"[^0-9a-z㐀-鿿]", "", clean_name(name).lower())


# ================================================================ 版本比較
_VER = re.compile(r"\d+(?:\.\d+)*")
_PRE = re.compile(r"(alpha|beta|rc|dev|pre(?:view)?|nightly|canary|insider)[-._]?(\d*)", re.I)
_STABLE_SUFFIX = re.compile(r"^[-.]?(?:release|final|stable|ga|lts|hotfix|patch|fix|r\d+)\b", re.I)
PRE_RANK = {"nightly": 0, "canary": 0, "dev": 1, "insider": 1, "alpha": 2, "beta": 3, "pre": 4, "preview": 4, "rc": 5}
OTHER_PRE = -1  # 有預發行後綴但無法判斷種類，例如 1.0.0-20250101（夜間組建）


def parse_version(text):
    """回傳 (數字段, 預發行等級, 預發行序號)。正式版等級為 9；無法解析回傳 None。"""
    if not text:
        return None
    text = str(text).split("+")[0]
    m = _VER.search(text)
    if not m:
        return None
    nums = [int(x) for x in m.group().split(".")]
    if len(nums) == 1 and re.fullmatch(r"20\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])", m.group()):
        nums = [int(m.group()[:4]), int(m.group()[4:6]), int(m.group()[6:])]  # 日期式版本
    while len(nums) > 1 and nums[-1] == 0:
        nums.pop()
    rest = text[m.end():]
    pre = _PRE.search(rest)
    if pre:
        return nums, PRE_RANK[pre.group(1).lower()], int(pre.group(2) or 0)
    if rest.startswith("-") and len(rest) > 1 and not _STABLE_SUFFIX.match(rest):
        return nums, OTHER_PRE, 0
    return nums, 9, 0


def is_prerelease(text):
    parsed = parse_version(text)
    return bool(parsed) and parsed[1] != 9


def _cmp_nums(a, b):
    size = max(len(a), len(b))
    a, b = a + [0] * (size - len(a)), b + [0] * (size - len(b))
    return (a > b) - (a < b)


def compare_versions(a, b):
    """a<b 回傳 -1，相同回傳 0，a>b 回傳 1，無法比較回傳 None。"""
    pa, pb = parse_version(a), parse_version(b)
    if not pa or not pb:
        return None
    # 1.2.3+45 與 1.2.3.45 是同一版的兩種寫法
    for left, right, raw in ((pa, pb, a), (pb, pa, b)):
        build = re.search(r"\+(\d+)", str(raw))
        if build and left[0] + [int(build.group(1))] == right[0]:
            return 0
    c = _cmp_nums(pa[0], pb[0])
    if c:
        return c
    if OTHER_PRE in (pa[1], pb[1]) and 9 not in (pa[1], pb[1]):
        return None  # 夜間組建與 alpha/beta 之間沒有可靠的先後
    ta, tb = pa[1:], pb[1:]
    return (ta > tb) - (ta < tb)


def trustworthy_version(text):
    """排除未設定時的預設值與內嵌元件的 git 版本描述。"""
    parsed = parse_version(text)
    if not parsed or parsed[0] in ([0], [1]):
        return False
    return not re.search(r"-\d+-g[0-9a-f]{6,}|\+[0-9a-f]{20,}", str(text))


def same_major(a, b):
    pa, pb = parse_version(a), parse_version(b)
    return bool(pa and pb) and pa[0][0] == pb[0][0]


TAG_VERSION = re.compile(r"^(?:[A-Za-z][\w.]*?[-/_]|[A-Za-z]{1,3}(?=\d))?[vV]?(\d+(?:\.\d+)+(?:[-+.][\w.+-]*)?)$|^[vV]?(20\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]))$")


def tag_version(tag):
    m = TAG_VERSION.match((tag or "").strip())
    return (m.group(1) or m.group(2)) if m else None


def pick_release(releases, pre):
    """依版本號（不是發布日期）挑出通道內最新的一版。"""
    best = None
    for r in releases:
        v = tag_version(r["tag"])
        if not v or (not pre and (r.get("prerelease") or is_prerelease(v))):
            continue
        if best is None or compare_versions(v, tag_version(best["tag"])) == 1:
            best = r
    return best


def best_version(registered, detected):
    """登錄檔可能過期，所以檔案版本較新時採用檔案版本。"""
    if not registered:
        return detected
    if not detected:
        return registered
    pa, pb = parse_version(registered), parse_version(detected)
    if not pa or not pb:
        return registered
    return detected if _cmp_nums(pa[0], pb[0]) < 0 else registered


def file_version(path):
    """讀取 exe 的 ProductVersion。"""
    try:
        api = ctypes.windll.version
        size = api.GetFileVersionInfoSizeW(path, None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not api.GetFileVersionInfoW(path, 0, size, buf):
            return None
        ptr, n = ctypes.c_void_p(), ctypes.c_uint()
        if not api.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(ptr), ctypes.byref(n)) or n.value < 4:
            return None
        lang, cp = struct.unpack("<HH", ctypes.string_at(ptr, 4))
        for key in ("ProductVersion", "FileVersion"):
            sub = f"\\StringFileInfo\\{lang:04x}{cp:04x}\\{key}"
            if api.VerQueryValueW(buf, sub, ctypes.byref(ptr), ctypes.byref(n)) and n.value:
                value = ctypes.wstring_at(ptr, n.value).split("\0")[0].strip()
                if re.fullmatch(r"\d+(?:\s*,\s*\d+)+", value):
                    value = re.sub(r"\s*,\s*", ".", value)
                value = re.sub(r"[,\s].*$", "", value)
                parsed = parse_version(value)
                if parsed and any(parsed[0]):
                    return value
    except (OSError, ValueError):
        pass
    return None


def _version_in_name(name):
    m = re.search(r"v?(\d+(?:\.\d+)+(?:-(?:alpha|beta|rc)[.\d]*)?)", name, re.I)
    return m.group(1) if m else None


def _ipa_version(path):
    try:
        with zipfile.ZipFile(path) as z:
            info = next((n for n in z.namelist() if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", n)), None)
            if info:
                return plistlib.loads(z.read(info)).get("CFBundleShortVersionString")
    except (OSError, ValueError, zipfile.BadZipFile, plistlib.InvalidFileException):
        pass
    return None


def _interface_version(folder):
    """部分工具會把自身版本寫在 interface.json，且會隨內建更新器更新。"""
    data = read_json(os.path.join(folder, "interface.json"), {}) or {}
    value = data.get("version") if isinstance(data, dict) else None
    return str(value) if value and parse_version(str(value)) else None


def detect_version(app, path, exe):
    """回傳 (版本, 來源)。資料夾名稱會因軟體自我更新而過時，所以同時參考版本檔與 exe。"""
    kind, primary = app.get("ver"), (None, "")
    if kind == "path":
        primary = (_version_in_name(os.path.basename(path.rstrip("\\"))), "folder")
    elif kind == "glob":
        hits = sorted(glob.glob(os.path.join(glob.escape(path), app["glob"])))
        primary = (_version_in_name(os.path.basename(hits[-1])) if hits else None, "file")
    elif kind == "manifest":
        primary = ((read_json(os.path.join(path, "manifest.json"), {}) or {}).get("version"), "manifest")
    elif kind == "ipa":
        primary = (_ipa_version(path), "package")
    elif kind == "properties":
        try:
            with open(os.path.join(path, "source.properties"), encoding="utf-8", errors="replace") as f:
                m = re.search(r"^Pkg\.Revision\s*=\s*(\S+)", f.read(), re.M)
            primary = (m.group(1) if m else None, "package")
        except OSError:
            pass
    elif kind == "command" and exe and os.path.isfile(exe):
        try:
            out = run([exe, "--version"], 8).stdout.decode("utf-8", "replace")
            primary = (_version_in_name(out), "command")
        except (OSError, subprocess.SubprocessError):
            pass
    exe_version = file_version(exe) if exe and exe.lower().endswith(".exe") and os.path.isfile(exe) else None
    if not kind:
        return (exe_version, "exe") if exe_version and trustworthy_version(exe_version) else (None, "")
    best, source = primary
    if os.path.isdir(path or ""):
        found = _interface_version(path)
        if found and (not best or compare_versions(found, best) == 1):
            best, source = found, "interface"
    if exe_version and trustworthy_version(exe_version) and kind in ("path", "glob"):
        if not best or (same_major(exe_version, best) and compare_versions(exe_version, best) == 1):
            best, source = exe_version, "exe"
    return (best, source) if best else (None, "")


def registry_version(r, exe, name):
    """登錄檔版本常在軟體自動更新後過期；exe 同主版號且較新時採用 exe。"""
    version, source = r["version"] or _version_in_name(r["name"]) or "", "registry"
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d{4,})\.0", version)
    if m and "python" in (r.get("publisher") or "").lower():
        return f"{m.group(1)}.{m.group(2)}.{int(m.group(3)) // 1000}", source  # Python 的 3.12.9150.0 即 3.12.9
    if exe and os.path.isfile(exe):
        found = file_version(exe)
        if found and trustworthy_version(found) and version and same_major(found, version) \
                and compare_versions(found, version) == 1:
            version, source = found, "exe"
    return version, source


# ================================================================ 資料來源
def read_registry():
    base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    roots = [(winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY), (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY),
             (winreg.HKEY_CURRENT_USER, 0)]
    out = []
    for hive, flag in roots:
        try:
            root = winreg.OpenKey(hive, base, 0, winreg.KEY_READ | flag)
        except OSError:
            continue
        with root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                try:
                    subkey = winreg.EnumKey(root, i)
                    with winreg.OpenKey(root, subkey) as key:
                        def val(field):
                            try:
                                return winreg.QueryValueEx(key, field)[0]
                            except OSError:
                                return None
                        name = val("DisplayName")
                        if not name or val("SystemComponent") == 1 or val("ParentKeyName"):
                            continue
                        icon = str(val("DisplayIcon") or "")
                        m = re.match(r'"?([^",]+?\.exe)', icon, re.I)
                        date = str(val("InstallDate") or "")
                        un = re.match(r'"?([A-Za-z]:\\[^"]+?\.exe)', str(val("UninstallString") or ""), re.I)
                        un_dir = os.path.dirname(un.group(1)) if un else ""
                        if re.search(r"\\(windows|system32)(\\|$)|Installer|Package Cache", un_dir, re.I):
                            un_dir = ""
                        out.append({
                            "name": str(name), "version": str(val("DisplayVersion") or ""),
                            "publisher": str(val("Publisher") or ""),
                            "date": f"{date[:4]}-{date[4:6]}-{date[6:]}" if re.fullmatch(r"\d{8}", date) else date,
                            "location": str(val("InstallLocation") or "").strip().strip('"'),
                            "uninstall_dir": un_dir, "key": subkey, "icon": icon,
                            "exe": m.group(1) if m else "",
                            "url": str(val("URLInfoAbout") or ""),
                        })
                except OSError:
                    continue
    return out


def read_appx():
    script = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
              "Get-AppxPackage | Where-Object { -not $_.IsFramework -and -not $_.NonRemovable -and "
              "$_.SignatureKind -ne 'System' -and $_.Publisher -notmatch 'O=Microsoft Corporation' } | "
              "Select-Object Name,@{n='Version';e={$_.Version.ToString()}},InstallLocation,"
              "@{n='DisplayName';e={try{[string](Get-AppxPackageManifest $_).Package.Properties.DisplayName}catch{''}}} | "
              "ConvertTo-Json -Compress")
    try:
        r = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], 45)
        data = json.loads(r.stdout.decode("utf-8-sig", "replace") or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    return [data] if isinstance(data, dict) else data


def _char_width(ch):
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in "WF" else 1


def _slice_columns(line, starts):
    cols, width, idx = [""] * len(starts), 0, 0
    for ch in line:
        while idx + 1 < len(starts) and width >= starts[idx + 1]:
            idx += 1
        cols[idx] += ch
        width += _char_width(ch)
    return [c.strip() for c in cols]


def parse_winget(text):
    lines = [x for x in text.replace("\r", "\n").split("\n") if x.strip()]
    sep = next((i for i, x in enumerate(lines) if len(x.strip()) > 20 and set(x.strip()) == {"-"}), None)
    if not sep:
        return []
    header, starts, width, prev_space = lines[sep - 1], [], 0, True
    gap = 2
    for i, ch in enumerate(header):
        if ch != " " and (prev_space and (i == 0 or header[max(0, i - gap):i] == " " * gap)):
            starts.append(width)
        prev_space = ch == " "
        width += _char_width(ch)
    if len(starts) < 4:
        return []
    rows = []
    for line in lines[sep + 1:]:
        cols = _slice_columns(line, starts)
        if len(cols) >= 4 and cols[1] and "." in cols[1]:
            rows.append({"name": cols[0], "id": cols[1], "version": cols[2], "available": cols[3]})
    return rows


def read_winget():
    try:
        r = run(["winget", "list", "--accept-source-agreements", "--disable-interactivity"], 120)
        return parse_winget(r.stdout.decode("utf-8", "replace"))
    except (OSError, subprocess.SubprocessError):
        return []


def read_npm():
    try:
        r = run(["npm.cmd", "ls", "-g", "--depth=0", "--json"], 45)
        deps = json.loads(r.stdout.decode("utf-8", "replace") or "{}").get("dependencies", {})
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    root = os.path.join(os.environ.get("APPDATA", ""), "npm", "node_modules")
    return [{"name": n, "version": d.get("version", ""), "path": os.path.join(root, *n.split("/"))}
            for n, d in deps.items()]


def classify(text):
    for category, pattern in CLASSIFY:
        if re.search(pattern, text, re.I):
            return category
    return FALLBACK_CATEGORY


def normalize_repo(value):
    value = (value or "").strip()
    m = re.search(r"github\.com[/:]([\w.-]+/[\w.-]+?)(?:\.git)?(?:[/?#].*)?$", value, re.I)
    if m:
        value = m.group(1)
    return value if re.fullmatch(r"[\w.-]+/[\w.-]+", value) else ""


def is_web_url(url):
    try:
        p = urllib.parse.urlparse(url or "")
    except ValueError:
        return False
    return p.scheme in ("http", "https") and bool(p.netloc)


# ================================================================ 盤點
def _item(id_, name, category, source, **kw):
    item = {"id": id_, "name": name, "category": category, "source": source, "version": "", "path": "",
            "exe": "", "publisher": "", "date": "", "repo": "", "homepage": "", "note": "",
            "winget_id": "", "available": "", "missing": False, "builtin": True, "notice": "",
            "icon_src": [], "reg_icon": "", "build": "", "target_build": "", "needs_update": False,
            "updated": "", "appid": "", "news_url": "", "version_source": ""}
    item.update(kw)
    return item


def _pick_registry(entries):
    best = entries[0]
    for e in entries[1:]:
        if compare_versions(e["version"], best["version"]) == 1:
            best = e
    return best


COMMAND_FALLBACK = {"Node.js": "node", "Python": "python"}


def find_main_exe(folder, name):
    """在安裝目錄第一層找最像主程式的 exe。"""
    try:
        exes = [f for f in os.listdir(folder) if f.lower().endswith(".exe")
                and not re.search(r"unins|uninstall|update|crash|helper|elevate|setup", f, re.I)]
    except OSError:
        return ""
    if not exes:
        return ""
    key = name_key(name)
    exes.sort(key=lambda f: (name_key(os.path.splitext(f)[0]) != key, key not in name_key(f), len(f)))
    best = exes[0]
    if len(exes) > 1 and key not in name_key(best) and name_key(os.path.splitext(best)[0]) not in key:
        return ""
    return os.path.join(folder, best)


def registry_paths(r, name):
    """回傳 (安裝路徑, 主程式)；優先用登錄檔，再用解除安裝程式所在目錄推得。"""
    exe = r["exe"] if os.path.isfile(r["exe"]) else ""
    path = r["location"] if r["location"] and os.path.isdir(r["location"]) else ""
    if not path and exe:
        path = os.path.dirname(exe)
    if not path and r.get("uninstall_dir") and os.path.isdir(r["uninstall_dir"]):
        path = r["uninstall_dir"]
    if not path and name in COMMAND_FALLBACK:
        found = shutil.which(COMMAND_FALLBACK[name])
        if found:
            exe, path = found, os.path.dirname(found)
    if path and not exe:
        exe = find_main_exe(path, name)
    return path, exe


def build_inventory(catalog, custom):
    with futures.ThreadPoolExecutor(max_workers=6) as pool:
        f_reg = pool.submit(read_registry)
        f_appx = pool.submit(read_appx)
        f_winget = pool.submit(read_winget)
        f_steam = pool.submit(sources.read_steam)
        f_epic = pool.submit(sources.read_epic)
        f_npm = pool.submit(read_npm)
        f_shortcuts = pool.submit(sources.read_shortcuts)
        registry = [r for r in f_reg.result() if not SKIP_REGISTRY.search(r["name"])]
        appx = {a["Name"]: a for a in f_appx.result() if a.get("Name") not in SKIP_APPX}
        winget = {}
        for row in f_winget.result():
            winget.setdefault(name_key(row["name"]), row)
        steam_games = f_steam.result()
        epic_games = f_epic.result()
        npm_pkgs = f_npm.result()
        shortcuts = f_shortcuts.result()
    steam_ids = {g["appid"] for g in steam_games}
    steam_names = {}
    for r in registry:
        m = re.fullmatch(r"Steam App (\d+)", r.get("key", ""))
        if m and m.group(1) in steam_ids:
            steam_names[m.group(1)] = r
    registry = [r for r in registry if not (re.fullmatch(r"Steam App (\d+)", r.get("key", ""))
                                            and r["key"].split()[-1] in steam_ids)]

    items, used = [], set()
    for app in catalog["apps"]:
        hits = []
        if app.get("match"):
            rx = re.compile(app["match"], re.I)
            hits = [r for r in registry if rx.search(r["name"])]
            used.update(id(r) for r in hits)
        reg = _pick_registry(hits) if hits else None
        pkg = appx.pop(app["appx"], None) if app.get("appx") else None

        path, exe = app.get("path", ""), ""
        if path and os.path.exists(path):
            if os.path.isfile(path):
                exe = path if path.lower().endswith(".exe") else ""
            elif app.get("exe"):
                candidate = os.path.join(path, app["exe"])
                exe = candidate if os.path.isfile(candidate) else ""
        else:
            path = ""
        if reg:
            reg_path, reg_exe = registry_paths(reg, app["name"])
            exe = exe or reg_exe
            path = path or reg_path
        if pkg:
            path = path or pkg.get("InstallLocation", "")

        found = bool(reg or pkg or path)
        if not found and not app.get("path"):
            continue  # 這台電腦沒有安裝，也沒有設定過路徑
        detected, detected_source = detect_version(app, path, exe) if path else (None, "")
        registered = (reg or {}).get("version") or (pkg or {}).get("Version") or ""
        chosen = best_version(registered, detected) or ""
        version_source = detected_source if detected and chosen == detected else "package" if pkg else "registry" if reg else ""
        win = winget.get(name_key(app["name"])) or (winget.get(name_key(reg["name"])) if reg else None)
        items.append(_item(
            app["id"], app["name"], app["category"], "appx" if pkg else "registry" if reg else "portable",
            version=chosen, version_source=version_source, path=path, exe=exe,
            publisher=(reg or {}).get("publisher", ""), date=(reg or {}).get("date", ""),
            repo=app.get("repo", ""), homepage=app.get("homepage", "") or (reg or {}).get("url", ""),
            notice=app.get("notice", ""), winget_id=(win or {}).get("id", ""), available=(win or {}).get("available", ""),
            missing=not found, reg_icon=(reg or {}).get("icon", "")))

    seen = {}
    for r in registry:
        if id(r) in used:
            continue
        key = name_key(r["name"])
        if key not in seen or compare_versions(r["version"], seen[key]["version"]) == 1:
            seen[key] = r
    for key, r in seen.items():
        name = clean_name(r["name"]) or r["name"]
        path, exe = registry_paths(r, name)
        version, version_source = registry_version(r, exe, name)
        win = winget.get(key)
        items.append(_item("reg-" + hashlib.sha1(key.encode()).hexdigest()[:10], name,
                           classify(f"{r['name']} {r['publisher']}"), "registry",
                           version=version, version_source=version_source, path=path,
                           exe=exe, publisher=r["publisher"], date=r["date"], reg_icon=r.get("icon", ""),
                           homepage=r["url"] if is_web_url(r["url"]) else "",
                           winget_id=(win or {}).get("id", ""), available=(win or {}).get("available", "")))

    for name, a in appx.items():
        shown = a.get("DisplayName") or ""
        label = APPX_NAMES.get(name) or (shown if shown and not shown.startswith("ms-resource") else name.split(".")[-1])
        win = winget.get(name_key(label))
        items.append(_item("appx-" + hashlib.sha1(name.encode()).hexdigest()[:10], label, classify(label), "appx",
                           version=a.get("Version", ""), version_source="package", path=a.get("InstallLocation", ""),
                           winget_id=(win or {}).get("id", ""), available=(win or {}).get("available", "")))

    for game in steam_games:
        reg = steam_names.get(game["appid"], {})
        name = clean_name(reg.get("name") or game["name"]) or game["name"]
        folder = game["path"] if os.path.isdir(game["path"]) else ""
        exe = find_main_exe(folder, game["name"]) if folder else ""
        real = sources.game_version(folder, exe, file_version) if folder else ""
        build = game["build"]
        items.append(_item("steam-" + game["appid"], name, "遊戲", "steam",
                           version=real or (f"build {build}" if build else ""), path=folder, exe=exe,
                           version_source="game" if real else "steam",
                           publisher=reg.get("publisher", ""), date=reg.get("date", ""), reg_icon=reg.get("icon", ""),
                           homepage=f"https://store.steampowered.com/app/{game['appid']}/",
                           news_url=f"https://store.steampowered.com/news/app/{game['appid']}",
                           appid=game["appid"], build=build, target_build=game["target"],
                           needs_update=game["needs_update"], updated=game["updated"],
                           icon_src=[{"k": "img", "p": game["icon"]}] if game["icon"] else []))

    for game in epic_games:
        exe = game["exe"] if os.path.isfile(game["exe"]) else ""
        key = re.sub(r"\W", "", game["id"])[:40]
        items.append(_item("epic-" + key, game["name"], "遊戲", "epic", version=game["version"], version_source="epic",
                           path=game["path"] if os.path.isdir(game["path"]) else "", exe=exe, publisher="Epic Games Store",
                           missing=not os.path.isdir(game["path"])))

    for pkg in npm_pkgs:
        items.append(_item("npm-" + hashlib.sha1(pkg["name"].encode()).hexdigest()[:10], pkg["name"], "開發工具", "npm",
                           version=pkg["version"], version_source="npm", path=pkg["path"],
                           homepage="https://www.npmjs.com/package/" + pkg["name"]))

    for c in custom:
        path = c.get("path", "")
        exe = path if path.lower().endswith(".exe") and os.path.isfile(path) else ""
        items.append(_item(c["id"], c["name"], c.get("category") or FALLBACK_CATEGORY, "custom",
                           version=c.get("version") or (file_version(exe) if exe else "") or "", path=path, exe=exe,
                           version_source="manual" if c.get("version") else "exe" if exe else "",
                           repo=c.get("repo", ""), homepage=c.get("homepage", ""),
                           missing=bool(path) and not os.path.exists(path), builtin=False))
    attach_icons(items, shortcuts=shortcuts)
    return items


ICON_HINTS = [(r"openjdk|java", [r"bin\javaw.exe", r"bin\java.exe"])]


def base_icon_sources(item):
    """同一軟體可能有多個圖示來源，依可靠度排序。"""
    out = list(item.get("icon_src") or [])
    if item["source"] == "appx" and item["path"]:
        out.append({"k": "appx", "p": item["path"]})
    if item["exe"]:
        out.append({"k": "pe", "p": item["exe"], "i": 0})
    located = icons.parse_icon_location(item.get("reg_icon"), item["path"] if os.path.isdir(item["path"] or "") else "")
    if located:
        out.append(located)
    path = item["path"] or ""
    if os.path.isdir(path) and os.path.isfile(os.path.join(path, "manifest.json")):
        out.append({"k": "ext", "p": path})
    low = path.lower()
    if low.endswith(".ipa"):
        out.append({"k": "ipa", "p": path})
    elif low.endswith(".zip"):
        out.append({"k": "zip", "p": path})
    return out


def attach_icons(items, shortcuts=None):
    table = {}
    for s in (sources.read_shortcuts() if shortcuts is None else shortcuts):
        table.setdefault(name_key(s["n"]), s)
    for item in items:
        src = base_icon_sources(item)
        key = name_key(item["name"])
        shortcut, exact = sources.match_shortcut(table, key)
        if shortcut:
            target = shortcut.get("t") or ""
            located = icons.parse_icon_location(shortcut.get("i"))
            if located:
                src.append(located)
            if target.lower().endswith(".exe") and os.path.isfile(target):
                src.append({"k": "pe", "p": target, "i": 0})
                if exact and not item["exe"] and not re.search(r"\\(windows|system32)\\", target, re.I):
                    item["exe"] = target
                    item["path"] = item["path"] or os.path.dirname(target)
        if item["source"] not in ("steam", "npm", "appx") and item["path"]:
            for pattern, rels in ICON_HINTS:
                if re.search(pattern, item["name"], re.I):
                    src += [{"k": "pe", "p": os.path.join(item["path"], rel), "i": 0} for rel in rels]
            src += icons.folder_candidates(item["path"], key)
        if item["source"] in ("steam", "epic") and item["path"]:
            biggest = icons.largest_exe(item["path"])
            if biggest:
                src.append(biggest)
        unique, seen = [], set()
        for c in src:
            mark = (c.get("k"), os.path.normcase(c.get("p") or ""), c.get("i") or 0)
            if c.get("p") and mark not in seen:
                seen.add(mark)
                unique.append(c)
        item["icon_src"] = unique
        item.pop("reg_icon", None)
    by_name = {x["name"]: x for x in items}
    for item in items:
        alias = by_name.get(ICON_ALIASES.get(item["name"], ""))
        if alias:
            item["icon_src"] = item["icon_src"] + alias["icon_src"]
    # 驅動、執行環境這類元件沒有自己的圖示時，附加同廠商軟體的候選來源（延遲解碼，避免掃描期間同步解圖）
    family = {}
    for item in items:
        vendor = re.sub(r"[^a-z0-9\u3400-\u9fff]", "", item["publisher"].lower())
        if vendor and "microsoft" not in vendor and vendor not in family and item["icon_src"]:
            family[vendor] = item["icon_src"]
    for item in items:
        vendor = re.sub(r"[^a-z0-9\u3400-\u9fff]", "", item["publisher"].lower())
        if vendor in family and family[vendor] is not item["icon_src"]:
            seen = {(c.get("k"), os.path.normcase(c.get("p") or ""), c.get("i") or 0) for c in item["icon_src"]}
            extra = [c for c in family[vendor] if (c.get("k"), os.path.normcase(c.get("p") or ""), c.get("i") or 0) not in seen]
            if extra:
                item["icon_src"] = item["icon_src"] + extra[:2]


# ================================================================ GitHub 發行版
TOKEN = {"value": ""}
PRE_WORDS = re.compile(r"alpha|beta|\brc\d*\b|-rc|pre(?:view|release)?\b|nightly|\bdev\b|canary|insider", re.I)


PROXY = {"mode": "system", "url": "", "user": "", "password": ""}


class _ProxyAuthError(OSError):
    pass


def parse_proxy_url(url):
    """回傳 (正規化網址, 錯誤碼)。接受 HTTP/HTTPS 與 SOCKS5/SOCKS5H 代理。"""
    url = (url or "").strip()
    if not url:
        return None, "proxy_invalid"
    if "://" not in url:
        url = "http://" + url
    p = urllib.parse.urlparse(url)
    scheme = (p.scheme or "").lower()
    if scheme in ("socks", "socks4", "socks4a"):
        return None, "proxy_socks"
    try:
        port = p.port
    except ValueError:
        port = None
    if scheme not in ("http", "https", "socks5", "socks5h") or not p.hostname or not port or p.username or p.path not in ("", "/"):
        return None, "proxy_invalid"
    host = f"[{p.hostname}]" if ":" in p.hostname else p.hostname
    return f"{scheme}://{host}:{port}", ""


def _recv_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise OSError("SOCKS5 connection closed")
        buf.extend(chunk)
    return bytes(buf)


def _socks5_connect(dest_host, dest_port, proxy, timeout):
    """透過 RFC 1928 / RFC 1929 SOCKS5 代理建立 TCP 連線（網域由代理端解析）。"""
    sock = socket.create_connection((proxy["host"], proxy["port"]), timeout=timeout)
    try:
        user, pwd = proxy.get("user") or "", proxy.get("password") or ""
        methods = b"\x00\x02" if user else b"\x00"
        sock.sendall(bytes([5, len(methods)]) + methods)
        ver, method = _recv_exact(sock, 2)
        if ver != 5:
            raise OSError("invalid SOCKS5 greeting")
        if method == 0xFF:
            raise _ProxyAuthError("SOCKS5 authentication required")
        if method == 0x02:
            if not user:
                raise _ProxyAuthError("SOCKS5 authentication required")
            ub, pb = user.encode("utf-8"), pwd.encode("utf-8")
            if len(ub) > 255 or len(pb) > 255:
                raise _ProxyAuthError("SOCKS5 credentials too long")
            sock.sendall(bytes([1, len(ub)]) + ub + bytes([len(pb)]) + pb)
            aver, status = _recv_exact(sock, 2)
            if aver != 1 or status != 0:
                raise _ProxyAuthError("SOCKS5 authentication failed")
        elif method != 0x00:
            raise OSError(f"unsupported SOCKS5 auth method {method}")
        try:
            ip = ipaddress.ip_address(dest_host)
            addr = (b"\x01" if ip.version == 4 else b"\x04") + ip.packed
        except ValueError:
            hb = dest_host.encode("idna")
            if len(hb) > 255:
                raise OSError("hostname too long for SOCKS5")
            addr = b"\x03" + bytes([len(hb)]) + hb
        sock.sendall(b"\x05\x01\x00" + addr + struct.pack("!H", int(dest_port)))
        ver, rep, _, atyp = _recv_exact(sock, 4)
        if ver != 5:
            raise OSError("invalid SOCKS5 reply")
        if rep != 0:
            raise OSError(f"SOCKS5 connect failed (code {rep})")
        if atyp == 1:
            _recv_exact(sock, 6)
        elif atyp == 4:
            _recv_exact(sock, 18)
        elif atyp == 3:
            ln = _recv_exact(sock, 1)[0]
            _recv_exact(sock, ln + 2)
        else:
            raise OSError("invalid SOCKS5 address type")
        return sock
    except BaseException:
        sock.close()
        raise


def _socks5_conn_factory(base_cls, proxy):
    class _Socks5Conn(base_cls):
        def connect(self):
            raw = _socks5_connect(self.host, self.port, proxy, self.timeout)
            if issubclass(base_cls, http.client.HTTPSConnection):
                try:
                    self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
                except BaseException:
                    raw.close()
                    raise
            else:
                self.sock = raw
    return _Socks5Conn


class _Socks5HTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, proxy):
        super().__init__()
        self._conn = _socks5_conn_factory(http.client.HTTPConnection, proxy)

    def http_open(self, req):
        return self.do_open(self._conn, req)


class _Socks5HTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, proxy, context=None):
        super().__init__(context=context)
        self._conn = _socks5_conn_factory(http.client.HTTPSConnection, proxy)

    def https_open(self, req):
        return self.do_open(self._conn, req, context=self._context)


def _parse_socks5_target(url, user="", password=""):
    p = urllib.parse.urlparse(url if "://" in url else "socks5://" + url)
    scheme = (p.scheme or "").lower()
    if scheme not in ("socks5", "socks5h", "socks") or not p.hostname or not p.port:
        return None
    u = user or urllib.parse.unquote(p.username or "")
    pw = password if user else urllib.parse.unquote(p.password or "")
    return {"host": p.hostname, "port": p.port, "user": u, "password": pw}


def _resolve_socks5(cfg=None):
    cfg = cfg or PROXY
    mode = cfg.get("mode", "system")
    if mode == "none":
        return None
    if mode == "custom" and cfg.get("url"):
        p = urllib.parse.urlparse(cfg["url"])
        if (p.scheme or "").lower() in ("socks5", "socks5h"):
            return _parse_socks5_target(cfg["url"], cfg.get("user") or "", cfg.get("password") or "")
        return None
    found = urllib.request.getproxies()
    primary = found.get("https") or found.get("http")
    if primary:
        if urllib.parse.urlparse(primary).scheme.lower() in ("socks5", "socks5h"):
            return _parse_socks5_target(primary)
        return None
    fallback = found.get("all") or found.get("socks") or ""
    if fallback:
        return _parse_socks5_target(fallback)
    return None


def proxy_map(cfg=None):
    """依設定產生代理對照表；系統模式交給 urllib 讀取環境變數與 Windows 網際網路選項。"""
    cfg = cfg or PROXY
    if cfg.get("mode") == "none":
        return {}
    if cfg.get("mode") == "custom" and cfg.get("url"):
        p = urllib.parse.urlparse(cfg["url"])
        if (p.scheme or "").lower() in ("socks5", "socks5h"):
            return {}
        cred = ""
        if cfg.get("user"):
            cred = urllib.parse.quote(cfg["user"], safe="") + ":" + urllib.parse.quote(cfg.get("password") or "", safe="") + "@"
        host = f"[{p.hostname}]" if ":" in (p.hostname or "") else p.hostname
        url = f"{p.scheme}://{cred}{host}:{p.port}"
        return {"http": url, "https": url}
    return None


def make_opener(*handlers, cfg=None):
    socks5 = _resolve_socks5(cfg)
    if socks5:
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _Socks5HTTPHandler(socks5),
            _Socks5HTTPSHandler(socks5),
            *handlers,
        )
    return urllib.request.build_opener(urllib.request.ProxyHandler(proxy_map(cfg)), *handlers)


def system_proxy():
    found = urllib.request.getproxies()
    return found.get("https") or found.get("http") or found.get("all") or found.get("socks") or ""


def urlopen_retry(req, timeout=25, attempts=2):
    """網路或代理偶爾在握手時中斷，查詢類請求重試一次。HTTP 錯誤不重試。"""
    for i in range(attempts):
        try:
            return make_opener().open(req, timeout=timeout)
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, OSError):
            if i == attempts - 1:
                raise
            time.sleep(1.5)


def github_headers():
    headers = {"User-Agent": "AppHub", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    token = os.environ.get("GITHUB_TOKEN") or TOKEN["value"]
    if token:
        headers["Authorization"] = "Bearer " + token
    return headers


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data, protect):
    """用 Windows DPAPI 加解密，只有目前的 Windows 使用者能解開。"""
    buf = ctypes.create_string_buffer(data, len(data))
    src, out = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), _Blob()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(out)):
        raise OSError("DPAPI failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def releases_from_atom(repo):
    """API 額度用完時，從發行版 Atom 摘要取得清單（沒有檔案資訊）。"""
    req = urllib.request.Request(f"https://github.com/{repo}/releases.atom", headers={"User-Agent": "AppHub"})
    with urlopen_retry(req) as resp:
        if urllib.parse.urlparse(resp.geturl()).hostname != "github.com":
            raise ValueError("unexpected host")
        text = resp.read(3_000_000).decode("utf-8", "replace")
    out = []
    for entry in re.findall(r"<entry>(.*?)</entry>", text, re.S):
        link = re.search(r'<link[^>]+href="([^"]+)"', entry)
        tag = re.search(r"/releases/tag/([^\"?#]+)", html.unescape(link.group(1))) if link else None
        if not tag:
            continue
        tag = urllib.parse.unquote(tag.group(1))
        title = html.unescape((re.search(r"<title>(.*?)</title>", entry, re.S) or [None, tag])[1]).strip()
        updated = (re.search(r"<updated>(.*?)</updated>", entry) or [None, ""])[1]
        out.append({"tag": tag, "name": title, "prerelease": bool(PRE_WORDS.search(f"{tag} {title}")),
                    "published": updated[:10], "url": f"https://github.com/{repo}/releases/tag/{urllib.parse.quote(tag)}",
                    "notes": "", "assets": None})
    return out


class RateLimited(Exception):
    def __init__(self, reset):
        super().__init__("rate limited")
        self.reset = reset


def _release_result(repo, releases, pre, etag, cached, now):
    pick = pick_release(releases, pre)
    compact = [{k: r.get(k) for k in ("tag", "prerelease", "published", "url")} for r in releases[:40]]
    if not pick:
        return {"tag": "", "url": f"https://github.com/{repo}/releases", "published": "", "notes": "", "etag": etag,
                "checked": now, "state": "no_release", "pre": pre, "list": compact, "v": 2}
    notes = pick.get("notes")
    if notes is None and cached and cached.get("tag") == pick["tag"]:
        notes = cached.get("notes", "")
    return {"tag": pick["tag"], "url": pick.get("url") or f"https://github.com/{repo}/releases", "published": pick.get("published", ""),
            "notes": (notes or "")[:1600], "etag": etag, "checked": now, "state": "ok", "pre": pre, "list": compact, "v": 2,
            "prerelease": bool(pick.get("prerelease")) or is_prerelease(tag_version(pick["tag"]))}


def fetch_release(repo, cached, pre=False):
    """取最近 30 筆發行版，依版本號挑出通道內最高的一版；未變動時用 ETag 省額度。"""
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases?per_page=30", headers=github_headers())
    if cached and cached.get("etag") and cached.get("v") == 2 and cached.get("list") is not None:
        req.add_header("If-None-Match", cached["etag"])
    now = time.time()
    try:
        with urlopen_retry(req, 20) as resp:
            body = json.load(resp)
            releases = [{"tag": r.get("tag_name", ""), "prerelease": bool(r.get("prerelease")),
                         "published": (r.get("published_at") or "")[:10], "url": r.get("html_url", ""),
                         "notes": r.get("body") or ""} for r in body if not r.get("draft")]
            etag = resp.headers.get("ETag", "")
        if not pre and releases and not pick_release(releases, False):
            # 最近 30 筆全是測試版時，正式版可能更早，補查一次 GitHub 的最新正式版
            try:
                with urlopen_retry(urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest",
                                                          headers=github_headers()), 20) as resp:
                    r = json.load(resp)
                    releases.append({"tag": r.get("tag_name", ""), "prerelease": False, "url": r.get("html_url", ""),
                                     "published": (r.get("published_at") or "")[:10], "notes": r.get("body") or ""})
            except urllib.error.HTTPError as e:
                if e.code in (403, 429):
                    raise RateLimited(int(e.headers.get("X-RateLimit-Reset") or 0)) from e
        return _release_result(repo, releases, pre, etag, cached, now)
    except urllib.error.HTTPError as e:
        if e.code == 304 and cached:
            return _release_result(repo, cached.get("list") or [], pre, cached.get("etag", ""), cached, now)
        if e.code == 404:
            return {"tag": "", "url": f"https://github.com/{repo}/releases", "published": "", "notes": "",
                    "etag": "", "checked": now, "state": "no_release", "pre": pre, "v": 2}
        if e.code in (403, 429):
            raise RateLimited(int(e.headers.get("X-RateLimit-Reset") or 0)) from e
        raise


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_web_opener = urllib.request.build_opener(_NoRedirect)


def fetch_release_web(repo, cached, pre=False):
    """API 額度用完時的備援：從 /releases/latest 的跳轉位址取得標籤，不佔 API 額度。"""
    try:
        entries = releases_from_atom(repo)
    except (OSError, ValueError, urllib.error.URLError):
        entries = []
    for e in entries:
        e["notes"] = None
    if pre or (entries and pick_release(entries, False)):
        return _release_result(repo, entries, pre, "", cached, time.time())
    # 摘要只有最近 10 筆；全是測試版時，改用 /releases/latest 的跳轉取得最新正式版
    url = f"https://github.com/{repo}/releases/latest"
    for _ in range(4):
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "AppHub"})
        try:
            with make_opener(_NoRedirect).open(req, timeout=20) as resp:
                location = resp.geturl()
                break
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308):
                location = urllib.parse.urljoin(url, e.headers.get("Location", ""))
                if urllib.parse.urlparse(location).hostname != "github.com":
                    raise ValueError("unexpected redirect") from e
                if "/releases/tag/" in location or not location.endswith("/releases/latest"):
                    break
                url = location  # 倉庫改名時先跟到新位址
                continue
            if e.code == 429:
                raise RateLimited(int(e.headers.get("X-RateLimit-Reset") or 0)) from e
            if e.code == 404:
                location = ""
                break
            raise
    else:
        raise ValueError("too many redirects")
    now = time.time()
    m = re.search(r"/releases/tag/([^?#]+)", location or "")
    if not m:
        return {"tag": "", "url": f"https://github.com/{repo}/releases", "published": "", "notes": "",
                "etag": "", "checked": now, "state": "no_release"}
    tag = urllib.parse.unquote(m.group(1))
    same = bool(cached) and cached.get("tag") == tag
    return {"tag": tag, "url": location, "published": cached.get("published", "") if same else "",
            "notes": cached.get("notes", "") if same else "", "etag": cached.get("etag", "") if same else "",
            "checked": now, "state": "ok", "pre": False}


# ================================================================ 狀態中心
class Hub:
    def __init__(self):
        self.lock = threading.RLock()
        self.catalog = read_json(CATALOG_PATH, {"categories": [FALLBACK_CATEGORY], "apps": []})
        local = read_json(LOCAL_CATALOG_PATH, {}) or {}
        self.catalog["apps"] = self.catalog["apps"] + local.get("apps", [])
        SKIP_APPX.update(local.get("skip_appx", []))
        APPX_NAMES.update(local.get("appx_names", {}))
        CLASSIFY[:] = [tuple(c) for c in local.get("classify", [])]
        ICON_ALIASES.update(local.get("icon_aliases", {}))
        data = read_json(DATA_PATH, {}) or {}
        self.data = {
            "categories": data.get("categories") or list(self.catalog["categories"]),
            "category_icons": data.get("category_icons") if isinstance(data.get("category_icons"), dict) else {},
            "overrides": data.get("overrides", {}), "custom": data.get("custom", []),
            "releases": data.get("releases", {}), "homepages": data.get("homepages", {}),
            "inventory": data.get("inventory", []), "scanned_at": data.get("scanned_at", 0),
            "checked_at": data.get("checked_at", 0),
            "settings": {**DEFAULT_SETTINGS, **(data.get("settings") or {})},
            "path_overrides": data.get("path_overrides", {}), "secrets": data.get("secrets", {}),
            "download_dir": data.get("download_dir", ""), "downloads": data.get("downloads", []),
            "self_update": data.get("self_update") or {},
        }
        try:
            stored = self.data["secrets"].get("github_token")
            TOKEN["value"] = _dpapi(base64.b64decode(stored), False).decode() if stored else ""
        except (OSError, ValueError):
            TOKEN["value"] = ""
        settings = self.data["settings"]
        PROXY.update(mode=settings.get("proxy_mode", "system"), url=settings.get("proxy_url", ""),
                     user=settings.get("proxy_user", ""), password="")
        try:
            sealed = self.data["secrets"].get("proxy_password")
            PROXY["password"] = _dpapi(base64.b64decode(sealed), False).decode() if sealed else ""
        except (OSError, ValueError):
            PROXY["password"] = ""
        if FALLBACK_CATEGORY not in self.data["categories"]:
            self.data["categories"].append(FALLBACK_CATEGORY)
        self.scan_state = {"running": False, "error": ""}
        self.check_state = {"running": False, "done": 0, "total": 0, "error": ""}

    def save(self):
        with self.lock:
            write_json(DATA_PATH, self.data)

    # ---------- 視圖
    def _is_skipped(self, latest, skipped):
        if not skipped or not latest:
            return False
        if latest == skipped:
            return True
        if latest.startswith("build ") or skipped.startswith("build "):
            return False
        return compare_versions(latest, skipped) in (0, -1)

    def _status(self, item, skipped=""):
        if item["missing"]:
            return "missing", item.get("available") or ""
        if item.get("source") == "steam" and item.get("build"):
            if item.get("needs_update"):
                target = item.get("target_build")
                latest = f"build {target}" if target else ""
                return ("skipped" if self._is_skipped(latest, skipped) else "update"), latest
            return "current", f"build {item['build']}"
        if item["repo"]:
            rel = self.data["releases"].get(item["repo"])
            if rel and rel.get("state") == "no_release":
                return "no_release", ""
            if rel and rel.get("tag"):
                c = compare_versions(item["version"], rel["tag"])
                status = {-1: "update", 0: "current", 1: "ahead"}.get(c, "unknown")
                if status == "update" and self._is_skipped(rel["tag"], skipped):
                    status = "skipped"
                return status, rel["tag"]
            if item.get("available"):
                latest = item["available"]
                return ("skipped" if self._is_skipped(latest, skipped) else "update"), latest
            return "unchecked", ""
        if item.get("available"):
            latest = item["available"]
            return ("skipped" if self._is_skipped(latest, skipped) else "update"), latest
        return ("current", item["version"]) if item.get("winget_id") else ("untracked", "")

    def view(self):
        with self.lock:
            out = []
            for raw in self.data["inventory"]:
                ov = self.data["overrides"].get(raw["id"], {})
                item = dict(raw)
                for field in ("category", "homepage", "note"):
                    if ov.get(field) is not None:
                        item[field] = ov[field]
                item["detected_version"] = item["version"]
                if ov.get("version"):
                    item["version"] = ov["version"]
                if item["category"] not in self.data["categories"]:
                    item["category"] = FALLBACK_CATEGORY
                item["hidden"] = bool(ov.get("hidden"))
                item["channel"] = ov.get("channel") or ("pre" if is_prerelease(item["version"]) else "stable")
                item["channel_auto"] = not ov.get("channel")
                item["skipped_version"] = ov.get("skipped_version") or ""
                if ov.get("version"):
                    item["version_source"] = "manual"
                item["homepage"] = item["homepage"] or (f"https://github.com/{item['repo']}" if item["repo"] else "") \
                    or self.data["homepages"].get(item.get("winget_id"), "")
                item["status"], item["latest"] = self._status(item, item["skipped_version"])
                rel = self.data["releases"].get(item["repo"]) if item["repo"] else None
                item["release_url"] = (rel or {}).get("url") or (f"https://github.com/{item['repo']}/releases" if item["repo"] else "") or item.get("news_url", "")
                item["published"] = (rel or {}).get("published", "")
                item["release_notes"] = (rel or {}).get("notes", "")
                out.append(item)
            return out

    def self_update_state(self):
        with self.lock:
            rel = self.data.get("self_update") or {}
        tag = rel.get("tag") or ""
        has_update = bool(tag and compare_versions(APP_VERSION, tag) == -1)
        return {
            "repo": APP_REPO,
            "current": APP_VERSION,
            "latest": tag,
            "has_update": has_update,
            "published": rel.get("published") or "",
            "url": rel.get("url") or f"https://github.com/{APP_REPO}/releases",
            "notes": rel.get("notes") or "",
            "checked_at": rel.get("checked") or 0,
            "state": rel.get("state") or "",
        }

    def check_self_update(self, force=True):
        with self.lock:
            cached = self.data.get("self_update") or None
        if not force and cached and time.time() - (cached.get("checked") or 0) <= CHECK_TTL and cached.get("v") == 2:
            return {"ok": True, "info": self.self_update_state()}
        try:
            try:
                result = fetch_release(APP_REPO, cached, False)
            except RateLimited:
                result = fetch_release_web(APP_REPO, cached, False)
        except RateLimited as e:
            when = time.strftime("%H:%M", time.localtime(e.reset)) if e.reset else ""
            return {"ok": False, "error": f"rate_limit|{when}"}
        except (OSError, ValueError, urllib.error.URLError) as e:
            return {"ok": False, "error": f"self_check_failed|{getattr(e, 'reason', e)}"}
        with self.lock:
            self.data["self_update"] = result
            self.save()
        return {"ok": True, "info": self.self_update_state()}

    def snapshot(self):
        with self.lock:
            return {"items": self.view(), "categories": list(self.data["categories"]),
                    "category_icons": dict(self.data["category_icons"]),
                    "scanned_at": self.data["scanned_at"], "checked_at": self.data["checked_at"],
                    "scan": dict(self.scan_state), "check": dict(self.check_state),
                    "settings": dict(self.data["settings"]),
                    "has_token": bool(os.environ.get("GITHUB_TOKEN") or TOKEN["value"]),
                    "token_from_env": bool(os.environ.get("GITHUB_TOKEN")),
                    "self_update": self.self_update_state()}

    def get(self, item_id):
        return next((x for x in self.view() if x["id"] == item_id), None)

    def icon_sources(self, ids):
        wanted = set(ids or [])
        if not wanted:
            return {}
        with self.lock:
            return {raw["id"]: raw.get("icon_src") for raw in self.data["inventory"] if raw["id"] in wanted}

    # ---------- 背景工作
    def start_scan(self, force=True):
        with self.lock:
            if self.scan_state["running"]:
                return False
            if not force and self.data["inventory"] and (time.time() - self.data.get("scanned_at", 0)) < SCAN_TTL:
                return False
            self.scan_state = {"running": True, "error": ""}
        threading.Thread(target=self._scan, daemon=True).start()
        return True

    def _scan(self):
        try:
            with self.lock:
                custom = list(self.data["custom"])
                moved = dict(self.data["path_overrides"])
            catalog = {**self.catalog, "apps": [{**a, "path": moved[a["id"]]} if a["id"] in moved else a
                                                for a in self.catalog["apps"]]}
            inventory = build_inventory(catalog, custom)
            with self.lock:
                self.data["inventory"] = inventory
                self.data["scanned_at"] = time.time()
                self.save()
                self.scan_state = {"running": False, "error": ""}
        except Exception as e:
            with self.lock:
                self.scan_state = {"running": False, "error": f"scan_failed|{e}"}
        finally:
            gc.collect()
            trim_memory()

    def start_check(self, force=False):
        with self.lock:
            if self.check_state["running"]:
                return False
            now = time.time()
            channels = {}
            for x in self.data["inventory"]:
                if x.get("repo") and not x.get("missing"):
                    chosen = self.data["overrides"].get(x["id"], {}).get("channel")
                    local = self.data["overrides"].get(x["id"], {}).get("version") or x.get("version")
                    pre = chosen == "pre" or (not chosen and is_prerelease(local))
                    channels[x["repo"]] = channels.get(x["repo"], False) or pre
            repos = sorted(channels)
            if not force:
                repos = [r for r in repos if now - self.data["releases"].get(r, {}).get("checked", 0) > CHECK_TTL
                         or bool(self.data["releases"].get(r, {}).get("pre")) != channels[r]
                         or self.data["releases"].get(r, {}).get("v") != 2]
            need_self = force or (now - (self.data.get("self_update") or {}).get("checked", 0) > CHECK_TTL)
            if need_self and not repos:
                threading.Thread(target=self.check_self_update, args=(force,), daemon=True).start()
                return False
            self.check_state = {"running": bool(repos), "done": 0, "total": len(repos), "error": ""}
            if not repos:
                return False
        threading.Thread(target=self._check, args=(repos, channels, need_self), daemon=True).start()
        return True

    def _check(self, repos, channels, check_self=False):
        error, failed = "", 0
        stop, use_web = threading.Event(), threading.Event()

        def work(repo):
            if stop.is_set():
                return repo, None, None
            with self.lock:
                cached = self.data["releases"].get(repo)
            try:
                pre = channels.get(repo, False)
                if not use_web.is_set():
                    try:
                        return repo, fetch_release(repo, cached, pre), None
                    except RateLimited:
                        use_web.set()
                return repo, fetch_release_web(repo, cached, pre), None
            except RateLimited as e:
                stop.set()
                return repo, None, e
            except (OSError, ValueError, urllib.error.URLError) as e:
                return repo, None, e

        with futures.ThreadPoolExecutor(max_workers=5) as pool:
            for repo, result, err in pool.map(work, repos):
                with self.lock:
                    if result:
                        self.data["releases"][repo] = result
                    if isinstance(err, RateLimited):
                        when = time.strftime("%H:%M", time.localtime(err.reset)) if err.reset else ""
                        error = f"rate_limit|{when}"
                    elif err:
                        failed += 1
                    self.check_state["done"] += 1
        if check_self and not stop.is_set():
            self.check_self_update(True)
        with self.lock:
            if not error and failed:
                error = f"check_failed|{failed}"
            self.data["checked_at"] = time.time()
            self.save()
            self.check_state = {**self.check_state, "running": False, "error": error}
        gc.collect()
        trim_memory()

    # ---------- 設定
    def update_settings(self, fields):
        with self.lock:
            current = self.data["settings"]
            for key, value in (fields or {}).items():
                if key in SETTING_CHOICES:
                    if value not in SETTING_CHOICES[key]:
                        return {"ok": False, "error": "invalid_setting"}
                    current[key] = value
                elif key == "accent":
                    if value and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(value)):
                        return {"ok": False, "error": "invalid_setting"}
                    current[key] = str(value or "")
                elif key == "font_scale":
                    if value not in (90, 100, 110, 120):
                        return {"ok": False, "error": "invalid_setting"}
                    current[key] = value
                elif key in ("auto_check", "show_non_github"):
                    current[key] = bool(value)
            self.save()
            return {"ok": True, "settings": dict(current)}

    # ---------- 網路
    def network_info(self):
        with self.lock:
            return {"mode": PROXY["mode"], "url": PROXY["url"], "user": PROXY["user"],
                    "has_password": bool(PROXY["password"]), "system_proxy": system_proxy()}

    def _proxy_candidate(self, cfg):
        mode = (cfg or {}).get("mode", "system")
        if mode not in ("system", "none", "custom"):
            return None, "invalid_setting"
        if mode != "custom":
            return {"mode": mode, "url": "", "user": "", "password": ""}, ""
        url, err = parse_proxy_url(cfg.get("url"))
        if err:
            return None, err
        user = str(cfg.get("user") or "").strip()[:200]
        password = cfg.get("password")
        if password in (None, "") and user and user == PROXY["user"]:
            password = PROXY["password"]  # 留空表示沿用已儲存的密碼
        return {"mode": "custom", "url": url, "user": user, "password": str(password or "") if user else ""}, ""

    def set_proxy(self, cfg):
        candidate, err = self._proxy_candidate(cfg)
        if err:
            return {"ok": False, "error": err}
        with self.lock:
            PROXY.update(candidate)
            s = self.data["settings"]
            s["proxy_mode"], s["proxy_url"], s["proxy_user"] = candidate["mode"], candidate["url"], candidate["user"]
            if candidate["password"]:
                self.data["secrets"]["proxy_password"] = base64.b64encode(_dpapi(candidate["password"].encode(), True)).decode()
            else:
                self.data["secrets"].pop("proxy_password", None)
            self.save()
        return {"ok": True, "info": self.network_info()}

    def test_proxy(self, cfg):
        """用尚未儲存的設定測試 GitHub 連線；查詢 rate_limit 不消耗 API 額度。"""
        candidate, err = self._proxy_candidate(cfg)
        if err:
            return {"ok": False, "error": err}
        opener = make_opener(cfg=candidate)
        result = {}
        try:
            start = time.time()
            with opener.open(urllib.request.Request("https://api.github.com/rate_limit", headers=github_headers()), timeout=15) as resp:
                core = json.load(resp).get("resources", {}).get("core", {})
            result.update(api_ms=round((time.time() - start) * 1000), remaining=core.get("remaining"), limit=core.get("limit"))
            start = time.time()
            with opener.open(urllib.request.Request("https://github.com/", method="HEAD", headers={"User-Agent": "AppHub"}), timeout=15):
                pass
            result["web_ms"] = round((time.time() - start) * 1000)
        except _ProxyAuthError:
            return {"ok": False, "error": "net_auth"}
        except urllib.error.HTTPError as e:
            return {"ok": False, "error": "net_auth" if e.code == 407 else f"net_failed|HTTP {e.code}"}
        except (urllib.error.URLError, OSError) as e:
            reason = getattr(e, "reason", e)
            if isinstance(reason, _ProxyAuthError):
                return {"ok": False, "error": "net_auth"}
            text = str(reason)
            if isinstance(reason, TimeoutError) or "timed out" in text:
                return {"ok": False, "error": "net_timeout"}
            if isinstance(reason, ConnectionRefusedError) or "10061" in text:
                return {"ok": False, "error": "net_refused"}
            if "407" in text:
                return {"ok": False, "error": "net_auth"}
            return {"ok": False, "error": f"net_failed|{text[:120]}"}
        return {"ok": True, **result}

    def reset_settings(self):
        with self.lock:
            self.data["settings"] = {**DEFAULT_SETTINGS, **{k: self.data["settings"].get(k, DEFAULT_SETTINGS[k])
                                                           for k in ("proxy_mode", "proxy_url", "proxy_user")}}
            self.save()
            return {"ok": True, "settings": dict(DEFAULT_SETTINGS)}

    # ---------- 使用者編輯
    def update_item(self, item_id, fields):
        with self.lock:
            ov = self.data["overrides"].setdefault(item_id, {})
            if "category" in fields and fields["category"] in self.data["categories"]:
                ov["category"] = fields["category"]
            if "note" in fields:
                ov["note"] = str(fields["note"])[:2000]
            if "homepage" in fields:
                url = str(fields["homepage"]).strip()
                if url and not is_web_url(url):
                    return {"ok": False, "error": "invalid_url"}
                ov["homepage"] = url
            if "version" in fields:
                value = str(fields["version"]).strip()[:40]
                if value:
                    ov["version"] = value
                else:
                    ov.pop("version", None)
            if "hidden" in fields:
                ov["hidden"] = bool(fields["hidden"])
            if "channel" in fields:
                if fields["channel"] not in ("stable", "pre", "auto"):
                    return {"ok": False, "error": "invalid_setting"}
                if fields["channel"] == "auto":
                    ov.pop("channel", None)
                else:
                    ov["channel"] = fields["channel"]
            if "skipped_version" in fields:
                value = str(fields["skipped_version"] or "").strip()[:60]
                if value:
                    ov["skipped_version"] = value
                else:
                    ov.pop("skipped_version", None)
            self.save()
        return {"ok": True}

    def set_item_path(self, item_id, path):
        """更新後的新位置：手動項目改紀錄本身，內建項目記在路徑覆寫裡。"""
        with self.lock:
            custom = next((c for c in self.data["custom"] if c["id"] == item_id), None)
            if custom:
                custom["path"] = path
            else:
                self.data["path_overrides"][item_id] = path
            self.save()

    def set_token(self, token):
        token = (token or "").strip()
        if not re.fullmatch(r"(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{20,250}", token):
            return {"ok": False, "error": "invalid_token"}
        try:
            sealed = base64.b64encode(_dpapi(token.encode(), True)).decode()
        except OSError:
            return {"ok": False, "error": "invalid_token"}
        with self.lock:
            self.data["secrets"]["github_token"] = sealed
            TOKEN["value"] = token
            self.save()
        return {"ok": True}

    def clear_token(self):
        with self.lock:
            self.data["secrets"].pop("github_token", None)
            TOKEN["value"] = ""
            self.save()
        return {"ok": True}

    def _clean_icon_id(self, icon):
        val = str(icon or "").strip()
        return val if re.fullmatch(r"[a-z0-9_-]{1,24}", val) else ""

    def add_category(self, name, icon=""):
        name = (name or "").strip()[:20]
        icon_id = self._clean_icon_id(icon)
        with self.lock:
            if not name:
                return {"ok": False, "error": "category_required"}
            if name in self.data["categories"]:
                return {"ok": False, "error": "category_exists"}
            self.data["categories"].insert(max(len(self.data["categories"]) - 1, 0), name)
            if icon_id:
                self.data["category_icons"][name] = icon_id
            self.save()
        return {"ok": True}

    def rename_category(self, old, new, icon=None):
        new = (new or "").strip()[:20]
        icon_id = self._clean_icon_id(icon) if icon is not None else None
        with self.lock:
            cats = self.data["categories"]
            if old == FALLBACK_CATEGORY:
                return {"ok": False, "error": "category_protected"}
            if old not in cats or not new:
                return {"ok": False, "error": "category_required"}
            if new != old and new in cats:
                return {"ok": False, "error": "category_exists"}
            if new != old:
                members = [x["id"] for x in self.view() if x["category"] == old]
                cats[cats.index(old)] = new
                for item_id in members:
                    self.data["overrides"].setdefault(item_id, {})["category"] = new
                prev_icon = self.data["category_icons"].pop(old, "")
                final_icon = icon_id if icon_id is not None else prev_icon
                if final_icon:
                    self.data["category_icons"][new] = final_icon
            elif icon_id is not None:
                if icon_id:
                    self.data["category_icons"][old] = icon_id
                else:
                    self.data["category_icons"].pop(old, None)
            self.save()
        return {"ok": True}

    def delete_category(self, name):
        with self.lock:
            if name == FALLBACK_CATEGORY or name not in self.data["categories"]:
                return {"ok": False, "error": "category_protected"}
            members = [x["id"] for x in self.view() if x["category"] == name]
            self.data["categories"].remove(name)
            self.data["category_icons"].pop(name, None)
            for item_id in members:
                self.data["overrides"].setdefault(item_id, {})["category"] = FALLBACK_CATEGORY
            self.save()
        return {"ok": True}

    def add_custom(self, form):
        name = str(form.get("name") or "").strip()[:80]
        path = str(form.get("path") or "").strip().strip('"')
        repo_text = str(form.get("repo") or "").strip()
        repo = normalize_repo(repo_text)
        homepage = str(form.get("homepage") or "").strip()
        if not name:
            return {"ok": False, "error": "name_required"}
        if path and not os.path.exists(path):
            return {"ok": False, "error": "path_not_found"}
        if repo_text and not repo:
            return {"ok": False, "error": "invalid_repo"}
        if homepage and not is_web_url(homepage):
            return {"ok": False, "error": "invalid_url"}
        with self.lock:
            category = form.get("category") if form.get("category") in self.data["categories"] else FALLBACK_CATEGORY
            entry = {"id": "custom-" + hashlib.sha1(f"{name}{time.time()}".encode()).hexdigest()[:10], "name": name,
                     "path": path, "repo": repo, "homepage": homepage, "category": category,
                     "version": str(form.get("version") or "").strip()[:40]}
            self.data["custom"].append(entry)
            exe = path if path.lower().endswith(".exe") and os.path.isfile(path) else ""
            self.data["inventory"].append(_item(entry["id"], name, category, "custom",
                                                version=entry["version"] or (file_version(exe) if exe else "") or "",
                                                path=path, exe=exe, repo=repo, homepage=homepage, builtin=False))
            self.save()
        return {"ok": True, "id": entry["id"]}

    def remove_custom(self, item_id):
        """只從 AppHub 移除紀錄，不碰磁碟上的檔案。"""
        with self.lock:
            if not any(c["id"] == item_id for c in self.data["custom"]):
                return {"ok": False, "error": "custom_only"}
            self.data["custom"] = [c for c in self.data["custom"] if c["id"] != item_id]
            self.data["inventory"] = [x for x in self.data["inventory"] if x["id"] != item_id]
            self.data["overrides"].pop(item_id, None)
            self.save()
        return {"ok": True}

    def fetch_homepage(self, item_id):
        item = self.get(item_id)
        if not item or not item.get("winget_id"):
            return {"ok": False, "error": "no_winget"}
        try:
            out = run(["winget", "show", "--id", item["winget_id"], "--exact", "--disable-interactivity",
                       "--accept-source-agreements"], 45).stdout.decode("utf-8", "replace")
        except (OSError, subprocess.SubprocessError):
            return {"ok": False, "error": "lookup_failed"}
        found = ""
        for label in (r"主页|Homepage", r"发布服务器 URL|Publisher Url"):
            m = re.search(rf"^\s*(?:{label})\s*[:：]\s*(https?://\S+)", out, re.M | re.I)
            if m:
                found = m.group(1)
                break
        if not found:
            return {"ok": False, "error": "no_homepage"}
        with self.lock:
            self.data["homepages"][item["winget_id"]] = found
            self.save()
        return {"ok": True, "url": found}
