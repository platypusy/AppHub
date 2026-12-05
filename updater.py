# -*- coding: utf-8 -*-
"""GitHub 發行版的查詢、下載、驗證與安裝。

安全原則：
- 只下載該倉庫在 github.com 上的發行檔，跳轉也只接受 GitHub 的網域。
- GitHub 提供 SHA-256 時一定核對，不符就刪檔。
- 下載後標記為網路來源，讓 Windows SmartScreen 照常把關。
- 不做靜默安裝；安裝程式以一般方式開啟，由使用者完成。
- 免安裝版解壓到新資料夾，不覆蓋舊資料夾。
"""
import ctypes
import functools
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from ctypes import wintypes

import core

ASSET_HOST = re.compile(r"^(?:github\.com|codeload\.github\.com|[\w.-]+\.githubusercontent\.com)$", re.I)
PRE_WORDS = re.compile(r"alpha|beta|\brc\d*\b|-rc|pre(?:view|release)?\b|nightly|\bdev\b|canary|insider", re.I)
HIDDEN = re.compile(
    r"\.(?:sha\d*|sha\d+sum|md5|sig|asc|pem|blockmap|ya?ml|json|txt|pdb|sym|dmg|pkg|deb|rpm|appimage|snap|flatpak|"
    r"tar\.xz|xz|bz2|zst|tar)$|(?:^|[-_. ])(?:mac|macos|darwin|osx|linux|ubuntu|debian|fedora|android|arm64|aarch64|"
    r"armv7|armhf|riscv64|freebsd|sources?|src|symbols|debug|dbgsym|ios|ipados|iphone)(?:[-_. ]|$)|debug[-_ ]?symbols?|dsym|\.app\.(?:tar\.gz|tgz|zip)$|\.tar\.gz$|\.tgz$", re.I)
PLAIN_TOKENS = {"win", "windows", "win64", "win32", "x64", "amd64", "x86", "setup", "installer", "portable",
                "release", "latest", "app", "zip", "exe", "msi", "the"}
BUSY = ("downloading", "installing", "extracting")
QUEUE_ACTIVE = ("queued", "resolving", "downloading", "verifying", "extracting")
QUEUE_TERMINAL = ("extracted", "placed", "installed", "ready", "revealed", "cancelled", "error")


# ================================================================ 查詢
def _api(url):
    req = urllib.request.Request(url, headers=core.github_headers())
    try:
        with core.urlopen_retry(req) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            raise core.RateLimited(int(e.headers.get("X-RateLimit-Reset") or 0)) from e
        raise


def _web(url):
    req = urllib.request.Request(url, headers={"User-Agent": "AppHub"})
    with core.urlopen_retry(req) as resp:
        if urllib.parse.urlparse(resp.geturl()).hostname != "github.com":
            raise ValueError("unexpected host")
        return resp.read(4_000_000).decode("utf-8", "replace")


def list_releases(repo, limit=25):
    try:
        data = _api(f"https://api.github.com/repos/{repo}/releases?per_page={limit}")
    except core.RateLimited:
        return core.releases_from_atom(repo), "web"
    out = []
    for r in data:
        if r.get("draft"):
            continue
        out.append({
            "tag": r.get("tag_name", ""), "name": r.get("name") or "", "prerelease": bool(r.get("prerelease")),
            "published": (r.get("published_at") or r.get("created_at") or "")[:10], "url": r.get("html_url", ""),
            "notes": (r.get("body") or "")[:4000],
            "assets": [{"name": a.get("name", ""), "size": a.get("size") or 0, "url": a.get("browser_download_url", ""),
                        "digest": a.get("digest") or ""} for a in r.get("assets") or []],
        })
    return out, "api"


def assets_from_web(repo, tag):
    page = _web(f"https://github.com/{repo}/releases/expanded_assets/{urllib.parse.quote(tag, safe='')}")
    found, seen = [], set()
    for href in re.findall(r'href="(/[^"]+/releases/download/[^"]+)"', page):
        href = html.unescape(href)
        name = urllib.parse.unquote(href.rsplit("/", 1)[-1])
        if name not in seen:
            seen.add(name)
            found.append({"name": name, "size": 0, "url": "https://github.com" + href, "digest": ""})
    return found


# ================================================================ 挑選檔案
def asset_kind(name):
    low = name.lower()
    if low.endswith(".msi"):
        return "msi"
    if low.endswith((".msix", ".msixbundle", ".appx", ".appxbundle", ".appinstaller")):
        return "msix"
    if low.endswith(".exe"):
        return "exe"
    if low.endswith(".zip"):
        return "zip"
    if low.endswith(".ipa"):
        return "ipa"
    if low.endswith(".apk"):
        return "apk"
    if low.endswith((".7z", ".rar", ".tar.gz", ".tgz")):
        return "archive"
    return "file"


def item_mode(item):
    path = item.get("path") or ""
    if path.lower().endswith(".ipa"):
        return "ipa"
    if item.get("source") in ("registry", "appx"):
        return "installed"
    if path and os.path.isfile(path):
        return "file"
    if path and os.path.isdir(path):
        return "folder"
    return "installed"


def _tokens(text):
    return {t for t in re.split(r"[^a-z0-9]+", text.lower()) if len(t) >= 3 and not t.isdigit() and t not in PLAIN_TOKENS}


def decide_action(kind, name, mode):
    setup = bool(re.search(r"setup|install", name, re.I))
    if kind in ("msi", "msix"):
        return "install"
    if kind == "exe":
        if mode == "installed" or setup:
            return "install"
        return "place" if mode == "file" else "reveal"
    if kind == "zip":
        return "extract" if mode == "folder" else "place" if mode == "file" else "reveal"
    if kind == "ipa" and mode == "ipa":
        return "place"
    return "reveal"


def rank_assets(assets, item):
    mode = item_mode(item)
    hint = _tokens(os.path.basename(item.get("path") or "") + " " + os.path.basename(item.get("exe") or ""))
    current_ext = os.path.splitext(item.get("path") or "")[1].lower()
    prefs = {
        "installed": {"msi": 6, "msix": 5, "exe": 5, "zip": 2, "archive": 1},
        "folder": {"zip": 7, "archive": 4, "exe": 2, "msi": 2, "msix": 1},
        "file": {"exe": 4, "zip": 3, "archive": 2, "msi": 1},
        "ipa": {"ipa": 8},
    }[mode]
    ranked = []
    for a in assets:
        name, kind = a["name"], asset_kind(a["name"])
        low = name.lower()
        if mode == "ipa":
            hidden = kind != "ipa"
        else:
            hidden = bool(HIDDEN.search(name)) or kind in ("file", "ipa", "apk")
        score = prefs.get(kind, 0)
        if re.search(r"win(?:dows)?|win64|win32", low):
            score += 3
        if re.search(r"x64|amd64|x86[_-]64|win64", low):
            score += 2
        elif re.search(r"x86|i[36]86|ia32|win32", low):
            score -= 1
        if kind == "exe" and re.search(r"setup|install", low):
            score += 2 if mode == "installed" else -1
        if "portable" in low:
            score += 2 if mode in ("folder", "file") else -1
        if mode == "file" and current_ext and low.endswith(current_ext):
            score += 8
        score += min(4, 1.5 * len(hint & _tokens(name)))
        ranked.append({**a, "kind": kind, "hidden": hidden, "score": round(score, 1),
                       "action": decide_action(kind, name, mode), "recommended": False})
    visible = [a for a in ranked if not a["hidden"]]
    if visible:
        max(visible, key=lambda a: a["score"])["recommended"] = True
    ranked.sort(key=lambda a: (a["hidden"], not a["recommended"], -a["score"], a["name"].lower()))
    return ranked


# ================================================================ 下載輔助
class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not trusted_url(newurl):
            raise urllib.error.URLError("untrusted_host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def trusted_url(url):
    p = urllib.parse.urlparse(url)
    return p.scheme == "https" and bool(ASSET_HOST.match(p.hostname or ""))


def valid_asset_url(url, repo):
    p = urllib.parse.urlparse(url)
    return p.scheme == "https" and p.hostname == "github.com" and \
        urllib.parse.unquote(p.path).lower().startswith(f"/{repo.lower()}/releases/download/")


def safe_filename(name):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", os.path.basename(name)).strip(" .")
    return name[:180] or "download"


def unique_path(path):
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    if stem.lower().endswith(".tar"):
        stem, ext = stem[:-4], ".tar" + ext
    n = 2
    while os.path.exists(f"{stem} ({n}){ext}"):
        n += 1
    return f"{stem} ({n}){ext}"


def mark_from_internet(path, url, repo):
    """寫入網路來源標記（Mark of the Web），讓 SmartScreen 照常檢查。"""
    try:
        with open(path + ":Zone.Identifier", "w", encoding="utf-8") as f:
            f.write(f"[ZoneTransfer]\r\nZoneId=3\r\nReferrerUrl=https://github.com/{repo}/releases\r\nHostUrl={url}\r\n")
    except OSError:
        pass


def signature(path):
    script = ("$s=Get-AuthenticodeSignature -LiteralPath $env:APPHUB_FILE;"
              "[pscustomobject]@{status=[string]$s.Status;signer=[string]$s.SignerCertificate.Subject}|ConvertTo-Json -Compress")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                           timeout=60, stdin=subprocess.DEVNULL, creationflags=core.NO_WINDOW,
                           env={**os.environ, "APPHUB_FILE": path})
        data = json.loads(r.stdout.decode("utf-8-sig", "replace") or "{}")
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"status": "unknown", "signer": ""}
    m = re.search(r"CN=(\"[^\"]+\"|[^,]+)", data.get("signer") or "")
    status = {"Valid": "valid", "NotSigned": "unsigned"}.get(data.get("status"), "invalid")
    return {"status": status, "signer": m.group(1).strip('"') if m else ""}


class SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
                ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]


def shell_run(file, params=None, cwd=None):
    """以一般方式開啟（會經過 UAC 與 SmartScreen），回傳行程控制代碼。"""
    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
    info.lpVerb, info.lpFile, info.lpParameters, info.lpDirectory, info.nShow = "open", file, params, cwd, 1
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    return info.hProcess


class UnsafeArchive(Exception):
    pass


def extract_zip(zip_path, target):
    """解壓到全新資料夾；拒絕會寫到資料夾外的路徑。單一頂層資料夾會被攤平。"""
    partial = target + ".apphub-partial"
    shutil.rmtree(partial, ignore_errors=True)
    os.makedirs(partial)
    root = os.path.realpath(partial)
    try:
        with zipfile.ZipFile(zip_path) as z:
            infos = [i for i in z.infolist() if i.filename.replace("\\", "/").strip("/")]
            tops = {i.filename.replace("\\", "/").split("/")[0] for i in infos}
            strip = len(tops) == 1 and all("/" in i.filename.replace("\\", "/").rstrip("/") or i.is_dir() for i in infos)
            for info in infos:
                rel = info.filename.replace("\\", "/")
                if strip:
                    rel = rel.split("/", 1)[1] if "/" in rel else ""
                if not rel.strip("/"):
                    continue
                parts = rel.split("/")
                if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel) or ".." in parts:
                    raise UnsafeArchive(info.filename)
                dest = os.path.realpath(os.path.join(partial, *parts))
                if not dest.startswith(root + os.sep):
                    raise UnsafeArchive(info.filename)
                if info.is_dir():
                    os.makedirs(dest, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with z.open(info) as src, open(dest, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1 << 20)
        os.replace(partial, target)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return target


def new_folder_name(old_name, old_version, tag):
    new_version = (re.search(r"\d+(?:\.\d+)+(?:-[\w.]+)?", tag) or [tag])[0]
    if old_version and old_version in old_name:
        return old_name.replace(old_version, new_version)
    return f"{old_name}-{safe_filename(tag)}"


def downloads_root():
    """預設下載位置。"""
    return os.path.join(os.environ.get("USERPROFILE", core.APP_DIR), "Downloads", "AppHub")


def _norm(path):
    return os.path.normcase(os.path.normpath(os.path.abspath(path)))


def _inside(child, parent):
    child, parent = _norm(child), _norm(parent)
    return child == parent or child.startswith(parent.rstrip("\\") + os.sep)


def validate_dir(path):
    """回傳 (正規化路徑, 錯誤碼)。拒絕磁碟根目錄、系統資料夾與無法寫入的位置。"""
    path = os.path.expandvars(str(path or "").strip().strip('"'))
    if not path or not os.path.isabs(path):
        return None, "dir_invalid"
    path = os.path.normpath(path)
    if re.fullmatch(r"[A-Za-z]:\\?", path) or re.fullmatch(r"\\\\[^\\]+\\[^\\]+\\?", path):
        return None, "dir_root"
    for key in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData"):
        system = os.environ.get(key)
        if system and _inside(path, system):
            return None, "dir_system"
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, f".apphub-write-test-{os.getpid()}")
        with open(probe, "w") as f:
            f.write("ok")
        os.remove(probe)
    except OSError:
        return None, "dir_unwritable"
    return path, ""


def _size(paths):
    total = 0
    for p in paths:
        try:
            total += os.path.getsize(p)
        except OSError:
            pass
    return total


def _order(a, b, dated):
    """版本號高的在前；無法比較的依發布順序。"""
    c = core.compare_versions(a["version"], b["version"]) if a["version"] and b["version"] else None
    if c:
        return -c
    if a["version"] and not b["version"]:
        return -1
    if b["version"] and not a["version"]:
        return 1
    return dated.index(a) - dated.index(b)


# ================================================================ 工作流程
class Updater:
    def __init__(self, hub):
        self.hub = hub
        self.lock = threading.Lock()
        self.listings = {}
        self.task = {"stage": "idle"}
        self.cancel_flag = threading.Event()
        self.migration = {"running": False, "done": 0, "total": 0, "moved": 0, "failed": 0, "error": ""}
        self.queue_items = []
        self.queue_running = False
        self.queue_cancel = threading.Event()
        self.queue_cancelled_ids = set()
        self.on_progress = None
        self.on_queue_done = None
        self._last_notify = 0.0
        self._adopt_legacy_downloads()

    # ---------- 下載位置
    def root(self):
        custom = self.hub.data.get("download_dir") or ""
        return custom if custom and os.path.isabs(custom) else downloads_root()

    def _records(self):
        with self.hub.lock:
            return [p for p in self.hub.data.setdefault("downloads", []) if os.path.isfile(p)]

    def _adopt_legacy_downloads(self):
        """舊版下載到預設位置的檔案沒有紀錄，啟動時補登；只認預設位置，避免收錄使用者的其他檔案。"""
        base = downloads_root()
        if not os.path.isdir(base):
            return
        with self.hub.lock:
            known = {_norm(p) for p in self.hub.data.setdefault("downloads", [])}
            for folder, _dirs, files in os.walk(base):
                for name in files:
                    path = os.path.join(folder, name)
                    if not name.endswith(".part") and _norm(path) not in known:
                        self.hub.data["downloads"].append(path)

    def _remember(self, path):
        with self.hub.lock:
            records = self.hub.data.setdefault("downloads", [])
            if _norm(path) not in {_norm(p) for p in records}:
                records.append(path)
            self.hub.save()

    def download_info(self):
        root, files = self.root(), self._records()
        inside = [p for p in files if _inside(p, root)]
        return {"path": root, "default": downloads_root(), "is_default": _norm(root) == _norm(downloads_root()),
                "count": len(files), "bytes": _size(files), "count_here": len(inside), "bytes_here": _size(inside),
                "migration": dict(self.migration)}

    def set_root(self, path, migrate):
        if path:
            new, err = validate_dir(path)
            if err:
                return {"ok": False, "error": err}
        else:
            new = downloads_root()
            os.makedirs(new, exist_ok=True)
        old = self.root()
        with self.lock:
            if self.task.get("stage") in BUSY or self.migration["running"] or self._queue_busy_locked():
                return {"ok": False, "error": "busy"}
            if _norm(new) == _norm(old):
                return {"ok": True, "info": self.download_info()}
            if migrate and (_inside(new, old) or _inside(old, new)):
                return {"ok": False, "error": "dir_nested"}
            files = [p for p in self._records() if _inside(p, old)] if migrate else []
            self.migration = {"running": bool(files), "done": 0, "total": len(files), "moved": 0, "failed": 0, "error": ""}
        with self.hub.lock:
            self.hub.data["download_dir"] = "" if _norm(new) == _norm(downloads_root()) else new
            self.hub.save()
        if files:
            threading.Thread(target=self._migrate, args=(files, old, new), daemon=True).start()
        return {"ok": True, "info": self.download_info()}

    def _migrate(self, files, old, new):
        moved, failed, mapping = 0, 0, {}
        for src in files:
            dest = unique_path(os.path.join(new, os.path.relpath(src, old)))
            try:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                had_mark = os.path.exists(src + ":Zone.Identifier")
                shutil.move(src, dest)
                if had_mark and not os.path.exists(dest + ":Zone.Identifier"):
                    mark_from_internet(dest, "", "")  # 跨磁碟搬移會遺失來源標記，重新補上
                mapping[_norm(src)] = dest
                moved += 1
            except OSError:
                failed += 1
            with self.lock:
                self.migration.update(done=self.migration["done"] + 1, moved=moved, failed=failed)
        # 只清掉因搬移而變空的資料夾，不碰其他內容
        for folder in sorted({os.path.dirname(p) for p in files}, key=len, reverse=True):
            while _inside(folder, old) and _norm(folder) != _norm(old):
                try:
                    os.rmdir(folder)
                except OSError:
                    break
                folder = os.path.dirname(folder)
        if _norm(old) == _norm(downloads_root()):
            try:
                os.rmdir(old)
            except OSError:
                pass
        with self.hub.lock:
            self.hub.data["downloads"] = [mapping.get(_norm(p), p) for p in self.hub.data.get("downloads", [])]
            self.hub.save()
        with self.lock:
            for key in ("file", "folder"):
                value = self.task.get(key) or ""
                if value and _inside(value, old):
                    self.task[key] = mapping.get(_norm(value)) or os.path.join(new, os.path.relpath(value, old))
            self.migration.update(running=False)

    def open_root(self):
        root = self.root()
        os.makedirs(root, exist_ok=True)
        subprocess.Popen(["explorer", os.path.normpath(root)])
        return {"ok": True}

    def _item(self, item_id):
        if item_id == core.SELF_ID:
            return {
                "id": core.SELF_ID,
                "name": "AppHub",
                "repo": core.APP_REPO,
                "version": core.APP_VERSION,
                "detected_version": core.APP_VERSION,
                "path": core.APP_DIR,
                "exe": sys.executable if core.FROZEN else "",
                "source": "portable",
                "channel": "stable",
            }
        item = self.hub.get(item_id)
        if not item or not item.get("repo"):
            return None
        return item

    def listing(self, item_id):
        item = self._item(item_id)
        if not item:
            return {"ok": False, "error": "no_repo"}
        try:
            releases, source = list_releases(item["repo"])
        except (OSError, ValueError, urllib.error.URLError, core.RateLimited) as e:
            return {"ok": False, "error": f"lookup_failed|{e}"}
        for r in releases:
            if r["assets"] is not None:
                r["assets"] = rank_assets(r["assets"], item)
            version = core.tag_version(r["tag"])
            r["version"] = version or ""
            r["prerelease"] = bool(r["prerelease"]) or core.is_prerelease(version)
            c = core.compare_versions(version, item.get("version")) if version and item.get("version") else None
            r["relation"] = {1: "newer", 0: "same", -1: "older"}.get(c, "")
        if releases and not core.pick_release(releases, False):
            try:  # 最近清單全是測試版時，補上 GitHub 標記的最新正式版
                extra = None
                if source == "api":
                    r = _api(f"https://api.github.com/repos/{item['repo']}/releases/latest")
                    if r.get("tag_name"):
                        extra = {"tag": r["tag_name"], "name": r.get("name") or "", "prerelease": False,
                                 "published": (r.get("published_at") or "")[:10], "url": r.get("html_url", ""),
                                 "notes": (r.get("body") or "")[:4000],
                                 "assets": rank_assets([{"name": a.get("name", ""), "size": a.get("size") or 0,
                                                         "url": a.get("browser_download_url", ""), "digest": a.get("digest") or ""}
                                                        for a in r.get("assets") or []], item)}
                else:
                    latest = core.fetch_release_web(item["repo"], None, False)
                    if latest.get("tag"):
                        extra = {"tag": latest["tag"], "name": latest["tag"], "prerelease": False, "published": "",
                                 "url": latest["url"], "notes": "", "assets": None}
                if extra and all(x["tag"] != extra["tag"] for x in releases):
                    version = core.tag_version(extra["tag"])
                    c = core.compare_versions(version, item.get("version")) if version and item.get("version") else None
                    extra.update(version=version or "", relation={1: "newer", 0: "same", -1: "older"}.get(c, ""))
                    releases.append(extra)
            except (OSError, ValueError, urllib.error.URLError, core.RateLimited):
                pass
        dated = list(releases)
        releases.sort(key=functools.cmp_to_key(lambda a, b: _order(a, b, dated)))
        best_stable, best_pre = core.pick_release(releases, False), core.pick_release(releases, True)
        with self.lock:
            self.listings[item_id] = {r["tag"]: r for r in releases}
        return {"ok": True, "releases": releases, "source": source, "mode": item_mode(item),
                "best_stable": (best_stable or {}).get("tag", ""), "best_pre": (best_pre or {}).get("tag", "")}

    def assets(self, item_id, tag):
        item = self._item(item_id)
        rel = self.listings.get(item_id, {}).get(tag)
        if not item or not rel:
            return {"ok": False, "error": "not_found"}
        if rel["assets"] is None:
            try:
                rel["assets"] = rank_assets(assets_from_web(item["repo"], tag), item)
            except (OSError, ValueError, urllib.error.URLError) as e:
                return {"ok": False, "error": f"lookup_failed|{e}"}
        return {"ok": True, "assets": rel["assets"]}

    def state(self):
        with self.lock:
            return dict(self.task)

    def start(self, item_id, tag, asset_name):
        item = self._item(item_id)
        rel = self.listings.get(item_id, {}).get(tag)
        asset = next((a for a in (rel or {}).get("assets") or [] if a["name"] == asset_name), None)
        if not item or not asset:
            return {"ok": False, "error": "not_found"}
        if not valid_asset_url(asset["url"], item["repo"]):
            return {"ok": False, "error": "untrusted_host"}
        with self.lock:
            if self.task.get("stage") in BUSY:
                return {"ok": False, "error": "busy"}
            if self.migration["running"]:
                return {"ok": False, "error": "busy"}
            folder = os.path.join(self.root(), safe_filename(item["repo"].replace("/", "_")), safe_filename(tag))
            self.cancel_flag.clear()
            self.task = {"stage": "downloading", "item_id": item_id, "name": item["name"], "tag": tag,
                         "asset": asset["name"], "action": asset["action"], "kind": asset["kind"], "received": 0,
                         "total": asset.get("size") or 0, "file": "", "folder": folder, "hash": "", "signature": None,
                         "error": "", "result": "", "repo": item["repo"]}
        threading.Thread(target=self._download, args=(asset, folder), daemon=True).start()
        return {"ok": True}

    def cancel(self):
        self.cancel_flag.set()
        return {"ok": True}

    def _set(self, **kw):
        with self.lock:
            self.task.update(kw)

    def _download(self, asset, folder):
        part = ""
        try:
            os.makedirs(folder, exist_ok=True)
            final = os.path.join(folder, safe_filename(asset["name"]))
            part = final + ".part"
            opener = core.make_opener(_SafeRedirect)
            req = urllib.request.Request(asset["url"], headers={"User-Agent": "AppHub", "Accept": "application/octet-stream"})
            sha = hashlib.sha256()
            with opener.open(req, timeout=30) as resp:
                if not trusted_url(resp.geturl()):
                    raise urllib.error.URLError("untrusted_host")
                total = int(resp.headers.get("Content-Length") or 0) or asset.get("size") or 0
                self._set(total=total)
                received = 0
                with open(part, "wb") as out:
                    while True:
                        if self.cancel_flag.is_set():
                            raise InterruptedError
                        chunk = resp.read(1 << 18)
                        if not chunk:
                            break
                        out.write(chunk)
                        sha.update(chunk)
                        received += len(chunk)
                        self._set(received=received)
            expected = (asset.get("digest") or "").lower()
            if expected.startswith("sha256:"):
                if sha.hexdigest() != expected.split(":", 1)[1]:
                    os.remove(part)
                    self._set(stage="error", error="hash_mismatch")
                    return
                hash_state = "verified"
            else:
                hash_state = "unavailable"
            os.replace(part, final)
            mark_from_internet(final, asset["url"], self.task.get("repo", ""))
            sig = signature(final) if asset_kind(final) in ("exe", "msi", "msix") else None
            self._remember(final)
            self._set(stage="ready", file=final, hash=hash_state, signature=sig, sha256=sha.hexdigest())
        except InterruptedError:
            if part and os.path.exists(part):
                os.remove(part)
            self._set(stage="cancelled", error="cancelled")
        except urllib.error.URLError as e:
            if part and os.path.exists(part):
                os.remove(part)
            reason = str(getattr(e, "reason", e))
            self._set(stage="error", error="untrusted_host" if "untrusted_host" in reason else f"download_failed|{reason}")
        except (OSError, ValueError) as e:
            if part and os.path.exists(part):
                os.remove(part)
            self._set(stage="error", error=f"download_failed|{e}")

    def run(self):
        """執行下載後的動作，由使用者按下按鈕觸發。"""
        task = self.state()
        if task.get("stage") != "ready" or not os.path.isfile(task.get("file") or ""):
            return {"ok": False, "error": "not_found"}
        item = self._item(task["item_id"]) or {}
        action, path = task["action"], task["file"]
        try:
            if action == "install":
                if task["kind"] == "msi":
                    handle = shell_run("msiexec.exe", f'/i "{path}"')
                else:
                    handle = shell_run(path, cwd=os.path.dirname(path))
                self._set(stage="installing")
                threading.Thread(target=self._wait_installer, args=(handle,), daemon=True).start()
                return {"ok": True}
            if action == "extract":
                current = (item.get("path") or "").rstrip("\\/")
                if not os.path.isdir(current):
                    return self._reveal_result(path)
                self._set(stage="extracting")
                target = unique_path(os.path.join(os.path.dirname(current), new_folder_name(
                    os.path.basename(current), item.get("detected_version") or item.get("version") or "", task["tag"])))
                threading.Thread(target=self._extract, args=(path, target, task["item_id"]), daemon=True).start()
                return {"ok": True}
            if action == "place":
                current = item.get("path") or ""
                if not os.path.isfile(current):
                    return self._reveal_result(path)
                dest = unique_path(os.path.join(os.path.dirname(current), os.path.basename(path)))
                shutil.copy2(path, dest)
                mark_from_internet(dest, "https://github.com/" + task["repo"], task["repo"])
                self.hub.set_item_path(task["item_id"], dest)
                self.hub.start_scan()
                self._set(stage="placed", result=dest)
                return {"ok": True}
            return self._reveal_result(path)
        except OSError as e:
            self._set(stage="error", error=f"launch_failed|{e}")
            return {"ok": False, "error": f"launch_failed|{e}"}

    def _reveal_result(self, path):
        subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
        self._set(stage="revealed", result=path)
        return {"ok": True}

    def _wait_installer(self, handle):
        if handle:
            _k32.WaitForSingleObject(handle, 0xFFFFFFFF)
            _k32.CloseHandle(handle)
        self.hub.start_scan()
        self._set(stage="installed")

    def _extract(self, zip_path, target, item_id):
        try:
            extract_zip(zip_path, target)
            if item_id != core.SELF_ID:
                self.hub.set_item_path(item_id, target)
                self.hub.start_scan()
            self._set(stage="extracted", result=target)
        except UnsafeArchive:
            self._set(stage="error", error="unsafe_zip")
        except (OSError, zipfile.BadZipFile, RuntimeError) as e:
            self._set(stage="error", error=f"extract_failed|{e}")

    def reveal(self):
        task = self.state()
        target = task.get("result") or task.get("file") or task.get("folder") or self.root()
        if os.path.isdir(target):
            subprocess.Popen(["explorer", os.path.normpath(target)])
        elif os.path.exists(target):
            subprocess.Popen(f'explorer /select,"{os.path.normpath(target)}"')
        else:
            return {"ok": False, "error": "not_found"}
        return {"ok": True}

    # ---------- 後台批次更新佇列
    def _queue_busy_locked(self):
        return self.queue_running or any(e["stage"] in QUEUE_ACTIVE or e["stage"] == "installing" for e in self.queue_items)

    def has_active_queue(self):
        with self.lock:
            return self.task.get("stage") in BUSY or self._queue_busy_locked()

    def _entry_score(self, e):
        st = e["stage"]
        if st in QUEUE_TERMINAL:
            return 100
        if st == "installing":
            return 95
        if st in ("verifying", "extracting"):
            return 92
        if st == "downloading":
            if e["total"] > 0:
                return max(6, min(90, 5 + int(e["received"] * 85 / e["total"])))
            return 30
        if st == "resolving":
            return 5
        return 0

    def queue_state(self):
        with self.lock:
            items = [dict(e) for e in self.queue_items]
            running = self.queue_running
        total = len(items)
        done = sum(1 for e in items if e["stage"] in QUEUE_TERMINAL)
        percent = round(sum(self._entry_score(e) for e in items) / total) if total else 0
        counts = {
            "completed": sum(1 for e in items if e["stage"] in ("extracted", "placed", "installed", "revealed")),
            "ready": sum(1 for e in items if e["stage"] == "ready"),
            "failed": sum(1 for e in items if e["stage"] == "error"),
            "cancelled": sum(1 for e in items if e["stage"] == "cancelled"),
            "active": sum(1 for e in items if e["stage"] in ("resolving", "downloading", "verifying", "extracting", "installing")),
            "queued": sum(1 for e in items if e["stage"] == "queued"),
        }
        return {"running": running, "total": total, "done": done, "percent": percent, "counts": counts, "items": items}

    def _notify_progress(self, force=False):
        now = time.monotonic()
        if not force and now - self._last_notify < 0.25:
            return
        self._last_notify = now
        cb = self.on_progress
        if cb:
            try:
                cb(self.queue_state())
            except Exception:
                pass

    def _set_queue_entry(self, entry, **kw):
        with self.lock:
            entry.update(kw)
            if entry["stage"] == "downloading" and entry["total"] > 0:
                entry["percent"] = min(100, round(entry["received"] * 100 / entry["total"]))
            elif entry["stage"] in QUEUE_TERMINAL:
                entry["percent"] = 100 if entry["stage"] not in ("cancelled", "error") else entry.get("percent", 0)
        self._notify_progress(force=("stage" in kw))

    def enqueue(self, specs):
        """加入一或多個軟體到後台更新佇列。specs 可為 item_id 字串或 {item_id, tag?, asset?}。"""
        if not specs:
            return {"ok": False, "error": "not_found"}
        added = 0
        with self.lock:
            if self.migration["running"]:
                return {"ok": False, "error": "busy"}
            # 若上一輪佇列已完全結束，先保留待安裝項、清除已終止的舊紀錄以免混雜
            if not self.queue_running and self.queue_items:
                self.queue_items = [e for e in self.queue_items if e["stage"] in ("ready", "installing")]
            existing_ids = {e["item_id"] for e in self.queue_items if e["stage"] not in ("cancelled", "error", "extracted", "placed", "installed", "revealed")}
            for spec in specs:
                if isinstance(spec, str):
                    item_id, tag, asset_name = spec, "", ""
                else:
                    item_id = (spec or {}).get("item_id") or ""
                    tag = (spec or {}).get("tag") or ""
                    asset_name = (spec or {}).get("asset") or ""
                if not item_id or item_id in existing_ids:
                    continue
                item = self._item(item_id)
                if not item:
                    continue
                self.queue_cancelled_ids.discard(item_id)
                self.queue_items.append({
                    "item_id": item_id,
                    "name": item["name"],
                    "repo": item["repo"],
                    "from_version": item.get("version") or "",
                    "tag": tag or item.get("latest") or "",
                    "want_tag": tag,
                    "want_asset": asset_name,
                    "asset": asset_name,
                    "action": "",
                    "kind": "",
                    "stage": "queued",
                    "received": 0,
                    "total": 0,
                    "percent": 0,
                    "file": "",
                    "folder": "",
                    "result": "",
                    "hash": "",
                    "signature": None,
                    "error": "",
                })
                existing_ids.add(item_id)
                added += 1
            if not added:
                return {"ok": True, "added": 0, "queue": self.queue_state()}
            start_worker = not self.queue_running
            if start_worker:
                self.queue_running = True
                self.queue_cancel.clear()
        self._notify_progress(force=True)
        if start_worker:
            threading.Thread(target=self._queue_worker, daemon=True).start()
        return {"ok": True, "added": added, "queue": self.queue_state()}

    def cancel_queue(self, item_id=None):
        with self.lock:
            if item_id:
                self.queue_cancelled_ids.add(item_id)
                for e in self.queue_items:
                    if e["item_id"] == item_id and e["stage"] == "queued":
                        e["stage"] = "cancelled"
                        e["error"] = "cancelled"
            else:
                self.queue_cancel.set()
                for e in self.queue_items:
                    if e["stage"] == "queued":
                        e["stage"] = "cancelled"
                        e["error"] = "cancelled"
        self._notify_progress(force=True)
        return {"ok": True, "queue": self.queue_state()}

    def clear_queue(self):
        with self.lock:
            self.queue_items = [e for e in self.queue_items if e["stage"] in QUEUE_ACTIVE or e["stage"] == "installing"]
        self._notify_progress(force=True)
        return {"ok": True, "queue": self.queue_state()}

    def _queue_worker(self):
        need_scan = False
        try:
            while True:
                with self.lock:
                    entry = next((e for e in self.queue_items if e["stage"] == "queued"), None)
                    if not entry:
                        self.queue_running = False
                        break
                if self.queue_cancel.is_set() or entry["item_id"] in self.queue_cancelled_ids:
                    self._set_queue_entry(entry, stage="cancelled", error="cancelled")
                    continue
                if self._process_queue_entry(entry):
                    need_scan = True
        finally:
            with self.lock:
                self.queue_running = False
            if need_scan:
                self.hub.start_scan()
            snap = self.queue_state()
            self._notify_progress(force=True)
            cb = self.on_queue_done
            if cb and snap["total"] > 0:
                try:
                    cb(snap)
                except Exception:
                    pass

    def _resolve_queue_asset(self, item, entry):
        want_tag = entry.get("want_tag") or ""
        want_asset = entry.get("want_asset") or ""
        if want_tag and want_asset:
            rel = self.listings.get(item["id"], {}).get(want_tag)
            asset = next((a for a in (rel or {}).get("assets") or [] if a["name"] == want_asset), None)
            if asset:
                return want_tag, asset, None
        lst = self.listing(item["id"])
        if not lst.get("ok"):
            return "", None, lst.get("error") or "lookup_failed"
        tag = want_tag or (lst["best_pre"] if item.get("channel") == "pre" else lst["best_stable"])
        if not tag and lst["releases"]:
            tag = lst["releases"][0]["tag"]
        rel = next((r for r in lst["releases"] if r["tag"] == tag), None)
        if not rel:
            return "", None, "not_found"
        assets = rel.get("assets")
        if assets is None:
            res = self.assets(item["id"], tag)
            if not res.get("ok"):
                return tag, None, res.get("error") or "lookup_failed"
            assets = res["assets"]
        if want_asset:
            asset = next((a for a in assets if a["name"] == want_asset), None)
        else:
            asset = next((a for a in assets if a.get("recommended")), None) or next((a for a in assets if not a.get("hidden")), None)
        if not asset:
            return tag, None, "no_assets"
        return tag, asset, None

    def _process_queue_entry(self, entry):
        item_id = entry["item_id"]
        item = self._item(item_id)
        if not item:
            self._set_queue_entry(entry, stage="error", error="not_found")
            return False
        self._set_queue_entry(entry, stage="resolving")
        tag, asset, err = self._resolve_queue_asset(item, entry)
        if err or not asset:
            self._set_queue_entry(entry, stage="error", error=err or "no_assets")
            return False
        if not valid_asset_url(asset["url"], item["repo"]):
            self._set_queue_entry(entry, stage="error", error="untrusted_host")
            return False
        if self.queue_cancel.is_set() or item_id in self.queue_cancelled_ids:
            self._set_queue_entry(entry, stage="cancelled", error="cancelled")
            return False

        folder = os.path.join(self.root(), safe_filename(item["repo"].replace("/", "_")), safe_filename(tag))
        self._set_queue_entry(entry, stage="downloading", tag=tag, asset=asset["name"], action=asset["action"],
                              kind=asset["kind"], folder=folder, received=0, total=asset.get("size") or 0, percent=0)
        part = ""
        try:
            os.makedirs(folder, exist_ok=True)
            final = os.path.join(folder, safe_filename(asset["name"]))
            part = final + ".part"
            opener = core.make_opener(_SafeRedirect)
            req = urllib.request.Request(asset["url"], headers={"User-Agent": "AppHub", "Accept": "application/octet-stream"})
            sha = hashlib.sha256()
            with opener.open(req, timeout=30) as resp:
                if not trusted_url(resp.geturl()):
                    raise urllib.error.URLError("untrusted_host")
                total = int(resp.headers.get("Content-Length") or 0) or asset.get("size") or 0
                self._set_queue_entry(entry, total=total)
                received = 0
                with open(part, "wb") as out:
                    while True:
                        if self.queue_cancel.is_set() or item_id in self.queue_cancelled_ids:
                            raise InterruptedError
                        chunk = resp.read(1 << 18)
                        if not chunk:
                            break
                        out.write(chunk)
                        sha.update(chunk)
                        received += len(chunk)
                        self._set_queue_entry(entry, received=received)
            self._set_queue_entry(entry, stage="verifying")
            expected = (asset.get("digest") or "").lower()
            if expected.startswith("sha256:"):
                if sha.hexdigest() != expected.split(":", 1)[1]:
                    os.remove(part)
                    self._set_queue_entry(entry, stage="error", error="hash_mismatch")
                    return False
                hash_state = "verified"
            else:
                hash_state = "unavailable"
            os.replace(part, final)
            mark_from_internet(final, asset["url"], item["repo"])
            sig = signature(final) if asset_kind(final) in ("exe", "msi", "msix") else None
            self._remember(final)

            action = asset["action"]
            if action == "extract":
                current = (item.get("path") or "").rstrip("\\/")
                if os.path.isdir(current):
                    self._set_queue_entry(entry, stage="extracting", file=final, hash=hash_state, signature=sig)
                    target = unique_path(os.path.join(os.path.dirname(current), new_folder_name(
                        os.path.basename(current), item.get("detected_version") or item.get("version") or "", tag)))
                    extract_zip(final, target)
                    if item_id != core.SELF_ID:
                        self.hub.set_item_path(item_id, target)
                    self._set_queue_entry(entry, stage="extracted", file=final, result=target, hash=hash_state, signature=sig)
                    return item_id != core.SELF_ID
            elif action == "place":
                current = item.get("path") or ""
                if os.path.isfile(current):
                    dest = unique_path(os.path.join(os.path.dirname(current), os.path.basename(final)))
                    shutil.copy2(final, dest)
                    mark_from_internet(dest, "https://github.com/" + item["repo"], item["repo"])
                    if item_id != core.SELF_ID:
                        self.hub.set_item_path(item_id, dest)
                    self._set_queue_entry(entry, stage="placed", file=final, result=dest, hash=hash_state, signature=sig)
                    return item_id != core.SELF_ID

            # 安裝程式或無法自動解壓的格式：遵循不靜默安裝原則，標記為就緒待使用者確認
            self._set_queue_entry(entry, stage="ready", file=final, result=final, hash=hash_state, signature=sig)
            return False
        except InterruptedError:
            if part and os.path.exists(part):
                os.remove(part)
            self._set_queue_entry(entry, stage="cancelled", error="cancelled")
            return False
        except UnsafeArchive:
            self._set_queue_entry(entry, stage="error", error="unsafe_zip")
            return False
        except urllib.error.URLError as e:
            if part and os.path.exists(part):
                os.remove(part)
            reason = str(getattr(e, "reason", e))
            self._set_queue_entry(entry, stage="error",
                                  error="untrusted_host" if "untrusted_host" in reason else f"download_failed|{reason}")
            return False
        except (OSError, ValueError, zipfile.BadZipFile, RuntimeError) as e:
            if part and os.path.exists(part):
                os.remove(part)
            self._set_queue_entry(entry, stage="error", error=f"download_failed|{e}")
            return False

    def run_queue_item(self, item_id):
        """啟動佇列中已下載就緒的安裝程式（由使用者主動點擊觸發，不做靜默安裝）。"""
        with self.lock:
            entry = next((e for e in self.queue_items if e["item_id"] == item_id), None)
            if not entry or entry["stage"] != "ready":
                return {"ok": False, "error": "not_found"}
            path, action, kind = entry.get("file") or "", entry.get("action") or "", entry.get("kind") or ""
        if not os.path.isfile(path):
            return {"ok": False, "error": "not_found"}
        try:
            if action == "install":
                if kind == "msi":
                    handle = shell_run("msiexec.exe", f'/i "{path}"')
                else:
                    handle = shell_run(path, cwd=os.path.dirname(path))
                self._set_queue_entry(entry, stage="installing")
                threading.Thread(target=self._wait_queue_installer, args=(entry, handle), daemon=True).start()
                return {"ok": True}
            subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
            self._set_queue_entry(entry, stage="revealed", result=path)
            return {"ok": True}
        except OSError as e:
            self._set_queue_entry(entry, stage="error", error=f"launch_failed|{e}")
            return {"ok": False, "error": f"launch_failed|{e}"}

    def _wait_queue_installer(self, entry, handle):
        if handle:
            _k32.WaitForSingleObject(handle, 0xFFFFFFFF)
            _k32.CloseHandle(handle)
        self.hub.start_scan()
        self._set_queue_entry(entry, stage="installed")

    def reveal_queue_item(self, item_id):
        with self.lock:
            entry = next((e for e in self.queue_items if e["item_id"] == item_id), None)
            target = (entry or {}).get("result") or (entry or {}).get("file") or (entry or {}).get("folder") or ""
        if not target:
            return {"ok": False, "error": "not_found"}
        if os.path.isdir(target):
            subprocess.Popen(["explorer", os.path.normpath(target)])
        elif os.path.exists(target):
            subprocess.Popen(f'explorer /select,"{os.path.normpath(target)}"')
        else:
            return {"ok": False, "error": "not_found"}
        return {"ok": True}
