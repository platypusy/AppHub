# -*- coding: utf-8 -*-
"""圖示載入：依序嘗試多個來源，只讀取資源，不執行任何程式。

候選來源格式：{"k": 類型, "p": 路徑, "i": 圖示索引}
類型：pe（exe/dll）、img（ico/png/jpg）、appx、ext（瀏覽器擴充）、ipa、zip
"""
import base64
import ctypes
import glob
import io
import json
import os
import re
import struct
import threading
import zipfile
import zlib

_PIL = None


def _pil():
    global _PIL
    if _PIL is None:
        from PIL import Image, ImageDraw
        _PIL = (Image, ImageDraw)
    return _PIL


SIZE = 64
_CACHE_MAX = 450
_MEM_CACHE_MAX = 160
_cache = {}
_disk_cache = None
_disk_dirty = False
_disk_lock = threading.Lock()
_disk_timer = None
_CACHE_FILE = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "AppHub", "icon_cache.json")


def _load_disk_cache():
    global _disk_cache
    if _disk_cache is not None:
        return _disk_cache
    with _disk_lock:
        if _disk_cache is not None:
            return _disk_cache
        try:
            with open(_CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                _disk_cache = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            _disk_cache = {}
        return _disk_cache


def _flush_disk_cache():
    global _disk_dirty, _disk_timer
    with _disk_lock:
        _disk_timer = None
        if not _disk_dirty or _disk_cache is None:
            return
        _disk_dirty = False
        if len(_disk_cache) > _CACHE_MAX:
            keys = list(_disk_cache.keys())[-_CACHE_MAX:]
            snap = {k: _disk_cache[k] for k in keys}
            _disk_cache.clear()
            _disk_cache.update(snap)
        else:
            snap = dict(_disk_cache)
    try:
        os.makedirs(os.path.dirname(_CACHE_FILE), exist_ok=True)
        tmp = _CACHE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(snap, f, separators=(",", ":"))
        os.replace(tmp, _CACHE_FILE)
    except OSError:
        pass


def _schedule_disk_flush():
    global _disk_dirty, _disk_timer
    with _disk_lock:
        _disk_dirty = True
        if _disk_timer is None:
            _disk_timer = threading.Timer(1.5, _flush_disk_cache)
            _disk_timer.daemon = True
            _disk_timer.start()


def _path_mtime(path):
    try:
        return int(os.path.getmtime(path))
    except OSError:
        return 0
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.LoadLibraryExW.restype = ctypes.c_void_p
_k32.LoadLibraryExW.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_uint]
_k32.FreeLibrary.argtypes = [ctypes.c_void_p]
_k32.FindResourceW.restype = ctypes.c_void_p
_k32.FindResourceW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
_k32.SizeofResource.restype = ctypes.c_uint
_k32.SizeofResource.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
_k32.LoadResource.restype = ctypes.c_void_p
_k32.LoadResource.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
_k32.LockResource.restype = ctypes.c_void_p
_k32.LockResource.argtypes = [ctypes.c_void_p]
_ENUM = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
_k32.EnumResourceNamesW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, _ENUM, ctypes.c_void_p]

JUNK_EXE = re.compile(r"unins|uninstall|update|crash|helper|elevate|setup|install|report|redist|vc_|dxsetup|service|^python|^pythonw", re.I)
SKIP_DIRS = {"node_modules", "__pycache__", "locales", ".git", "site-packages", "lib", "logs", "cache", "temp", "tmp"}


def _resource(hmod, name, rtype):
    res = _k32.FindResourceW(hmod, name, rtype)
    if not res:
        return None
    size = _k32.SizeofResource(hmod, res)
    ptr = _k32.LockResource(_k32.LoadResource(hmod, res))
    return ctypes.string_at(ptr, size) if ptr and size else None


def _pe_icon(path, index=0):
    hmod = _k32.LoadLibraryExW(path, None, 0x00000002 | 0x00000020)  # 僅作為資源資料載入
    if not hmod:
        return None
    try:
        names = []

        def collect(_h, _t, name, _p):
            value = name or 0
            names.append(value if value < 0x10000 else ctypes.wstring_at(value))
            return 1

        callback = _ENUM(collect)
        _k32.EnumResourceNamesW(hmod, 14, callback, None)
        if not names:
            return None
        if index < 0 and -index in names:
            name = -index
        else:
            name = names[index] if 0 <= index < len(names) else names[0]
        key = name if isinstance(name, int) else ctypes.cast(ctypes.c_wchar_p(name), ctypes.c_void_p)
        group = _resource(hmod, key, 14)
        if not group or len(group) < 6:
            return None
        best = None
        for i in range(int.from_bytes(group[4:6], "little")):
            entry = group[6 + i * 14: 20 + i * 14]
            width = entry[0] or 256
            bits = int.from_bytes(entry[6:8], "little")
            rank = (width >= SIZE, -abs(width - SIZE), bits)
            if best is None or rank > best[0]:
                best = (rank, entry, int.from_bytes(entry[12:14], "little"))
        if not best:
            return None
        data = _resource(hmod, best[2], 3)
        if not data:
            return None
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return data
        return b"\x00\x00\x01\x00\x01\x00" + best[1][:12] + (22).to_bytes(4, "little") + data
    finally:
        _k32.FreeLibrary(hmod)


def _decode(raw):
    if not raw:
        return None
    Image, _ = _pil()
    try:
        im = Image.open(io.BytesIO(raw))
        if getattr(im, "format", "") == "ICO":
            sizes = sorted(im.info.get("sizes", []), reverse=True)
            if sizes:
                im.size = sizes[0]
        return im.convert("RGBA")
    except Exception:
        return _decode_cgbi(raw)


def _decode_cgbi(raw):
    """解碼 iOS 專用的 CgBI PNG（BGRA、無 zlib 標頭）。"""
    try:
        if raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[12:16] != b"CgBI":
            return None
        pos, idat, width, height = 8, bytearray(), 0, 0
        while pos < len(raw):
            length = struct.unpack(">I", raw[pos:pos + 4])[0]
            kind, body = raw[pos + 4:pos + 8], raw[pos + 8:pos + 8 + length]
            if kind == b"IHDR":
                width, height, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", body)
                if depth != 8 or color != 6 or interlace:
                    return None
            elif kind == b"IDAT":
                idat += body
            pos += length + 12
        data = zlib.decompress(bytes(idat), -15)
        stride = width * 4
        out, prev = bytearray(), bytearray(stride)
        for y in range(height):
            start = y * (stride + 1)
            ftype, row = data[start], bytearray(data[start + 1:start + 1 + stride])
            for i in range(stride):
                a = row[i - 4] if i >= 4 else 0
                b = prev[i]
                c = prev[i - 4] if i >= 4 else 0
                if ftype == 1:
                    row[i] = (row[i] + a) & 255
                elif ftype == 2:
                    row[i] = (row[i] + b) & 255
                elif ftype == 3:
                    row[i] = (row[i] + (a + b) // 2) & 255
                elif ftype == 4:
                    p = a + b - c
                    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                    row[i] = (row[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
            out += row
            prev = row
        for i in range(0, len(out), 4):
            out[i], out[i + 2] = out[i + 2], out[i]
        Image, _ = _pil()
        return Image.frombytes("RGBA", (width, height), bytes(out))
    except Exception:
        return None


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read(8_000_000)
    except OSError:
        return None


def _appx_logo(folder):
    raw = _read(os.path.join(folder, "AppxManifest.xml"))
    if not raw:
        return None
    text = raw.decode("utf-8", "replace")
    m = re.search(r'Square44x44Logo="([^"]+)"', text) or re.search(r'Square150x150Logo="([^"]+)"', text) \
        or re.search(r"<Logo>([^<]+)</Logo>", text)
    if not m:
        return None
    logo = os.path.join(folder, m.group(1).replace("/", os.sep))
    stem, ext = os.path.splitext(logo)
    variants = glob.glob(glob.escape(stem) + ".*" + ext)

    def rank(p):
        low = os.path.basename(p).lower()
        target = re.search(r"targetsize-(\d+)", low)
        scale = re.search(r"scale-(\d+)", low)
        size = int(target.group(1)) if target else int(44 * int(scale.group(1)) / 100) if scale else 44
        contrast = "contrast-" in low
        light = "lightunplated" in low
        unplated = "unplated" in low
        return (contrast, light, not unplated, abs(size - SIZE))

    for path in sorted(variants, key=rank) + [logo]:
        im = _decode(_read(path))
        if im is not None:
            return im
    return None


def _extension_icon(folder):
    try:
        with open(os.path.join(folder, "manifest.json"), encoding="utf-8") as f:
            icons = json.load(f).get("icons") or {}
    except (OSError, ValueError):
        return None
    for size in sorted(icons, key=lambda v: int(v) if str(v).isdigit() else 0, reverse=True):
        im = _decode(_read(os.path.join(folder, str(icons[size]).lstrip("/\\"))))
        if im is not None:
            return im
    return None


def _ipa_icon(path):
    try:
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if re.fullmatch(r"Payload/[^/]+\.app/[^/]*(?:AppIcon|Icon)[^/]*\.png", n, re.I)]
            for name in sorted(names, key=lambda n: ("@3x" not in n, "@2x" not in n, "ipad" in n.lower())):
                im = _decode(z.read(name))
                if im is not None:
                    return im
    except (OSError, zipfile.BadZipFile, KeyError):
        pass
    return None


def _zip_icon(path):
    pattern = re.compile(r"(?:[^/]+/){0,3}(?:favicon|icon|logo)\.(?:png|ico)$", re.I)
    try:
        with zipfile.ZipFile(path) as z:
            hits = [i for i in z.infolist() if pattern.fullmatch(i.filename) and i.file_size < 3_000_000]
            for info in sorted(hits, key=lambda i: (i.filename.count("/"), -i.file_size)):
                im = _decode(z.read(info))
                if im is not None:
                    return im
    except (OSError, zipfile.BadZipFile):
        pass
    return None


def load(candidate):
    kind, path = candidate.get("k"), candidate.get("p") or ""
    if not path or not os.path.exists(path):
        return None
    if kind == "pe":
        im = _decode(_pe_icon(path, int(candidate.get("i") or 0)))
        return im if im is not None else _decode(_read(path))  # MSI 圖示常是副檔名為 exe 的 ICO
    if kind == "img":
        return _decode(_read(path))
    if kind == "appx":
        return _appx_logo(path)
    if kind == "ext":
        return _extension_icon(path)
    if kind == "ipa":
        return _ipa_icon(path)
    if kind == "zip":
        return _zip_icon(path)
    return None


def _usable(im):
    return im is not None and im.width > 0 and im.getchannel("A").getextrema()[1] > 16


def _legible(im):
    """純白或純黑的透明圖示放到對比底色上，讓它在深淺主題都看得見。"""
    Image, ImageDraw = _pil()
    pixels = list(im.resize((32, 32), Image.BILINEAR).getdata())
    solid = [p for p in pixels if p[3] > 128]
    if not solid or len(solid) / len(pixels) > 0.72:
        return im
    lum = sum(0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2] for p in solid) / len(solid) / 255
    if 0.16 <= lum <= 0.82:
        return im
    size = SIZE * 3
    tile = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    fill = (43, 43, 46, 255) if lum > 0.82 else (242, 242, 240, 255)
    ImageDraw.Draw(tile).rounded_rectangle((0, 0, size - 1, size - 1), size // 5, fill=fill)
    art = im.copy()
    art.thumbnail((int(size * 0.68), int(size * 0.68)), Image.LANCZOS)
    if art.width < size * 0.5 and art.height < size * 0.5:
        scale = size * 0.68 / max(art.size)
        art = art.resize((round(art.width * scale), round(art.height * scale)), Image.LANCZOS)
    tile.alpha_composite(art, ((size - art.width) // 2, (size - art.height) // 2))
    return tile.resize((SIZE, SIZE), Image.LANCZOS)


def _to_uri(im):
    Image, _ = _pil()
    im = im.copy()
    bbox = im.getchannel("A").getbbox()
    if bbox:
        im = im.crop(bbox)
    im = _legible(im)
    im.thumbnail((SIZE, SIZE), Image.LANCZOS)
    canvas = Image.new("RGBA", (max(im.size), max(im.size)), (0, 0, 0, 0))
    canvas.paste(im, ((canvas.width - im.width) // 2, (canvas.height - im.height) // 2))
    buf = io.BytesIO()
    canvas.save(buf, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def uri(candidates):
    """回傳第一個可用來源的 data URI（優先命中磁碟快取以降低 CPU 與重啟延遲）。"""
    disk = _load_disk_cache()
    for candidate in candidates or []:
        path = candidate.get("p") or ""
        kind = candidate.get("k")
        idx = int(candidate.get("i") or 0)
        norm_path = os.path.normcase(path)
        dkey = f"{kind}|{norm_path}|{idx}"
        mtime = _path_mtime(path) if path else 0
        if mtime:
            hit = disk.get(dkey)
            if hit and hit.get("m") == mtime:
                val = hit.get("u")
                if val:
                    return val
                continue
        key = (kind, norm_path, idx)
        if key not in _cache:
            try:
                im = load(candidate)
                val = _to_uri(im) if _usable(im) else None
            except Exception:
                val = None
            if mtime and val:
                with _disk_lock:
                    disk[dkey] = {"m": mtime, "u": val}
                _schedule_disk_flush()
                return val
            if len(_cache) >= _MEM_CACHE_MAX:
                _cache.pop(next(iter(_cache)), None)
            _cache[key] = val
        if _cache[key]:
            return _cache[key]
    return None


def parse_icon_location(value, base=""):
    """解析 'path,index' 形式的圖示位置，回傳候選來源。"""
    value = os.path.expandvars((value or "").strip().strip('"'))
    if not value:
        return None
    index = 0
    m = re.match(r"^(.*?)[,;]\s*(-?\d+)\s*$", value)
    if m:
        value, index = m.group(1).strip().strip('"'), int(m.group(2))
    if base and not os.path.isabs(value):
        value = os.path.join(base, value)
    ext = os.path.splitext(value)[1].lower()
    if ext in (".exe", ".dll", ".ocx", ".cpl"):
        return {"k": "pe", "p": value, "i": index}
    if ext in (".ico", ".png", ".jpg", ".jpeg", ".bmp", ".webp"):
        return {"k": "img", "p": value, "i": 0}
    return None


def largest_exe(folder):
    """遊戲資料夾裡最大的非輔助 exe 通常就是遊戲本體。"""
    try:
        exes = [e for e in os.scandir(folder) if e.name.lower().endswith(".exe") and e.is_file()
                and not JUNK_EXE.search(e.name)]
    except OSError:
        return None
    if not exes:
        return None
    return {"k": "pe", "p": max(exes, key=lambda e: e.stat().st_size).path, "i": 0}


def folder_candidates(folder, key, limit=6):
    """在安裝目錄淺層尋找名稱相符的 exe 或圖示檔。"""
    if not folder or not os.path.isdir(folder):
        return []
    found, queue, seen = [], [(folder, 0)], 0
    while queue and seen < 1500:
        current, depth = queue.pop(0)
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue
        for entry in entries:
            seen += 1
            try:
                if entry.is_dir(follow_symlinks=False):
                    if depth < 3 and entry.name.lower() not in SKIP_DIRS:
                        queue.append((entry.path, depth + 1))
                    continue
            except OSError:
                continue
            stem, ext = os.path.splitext(entry.name)
            ext = ext.lower()
            norm = re.sub(r"[^0-9a-z㐀-鿿]", "", stem.lower())
            if ext == ".exe" and not JUNK_EXE.search(entry.name):
                match = 0 if norm == key else 1 if len(norm) >= 3 and (norm in key or key in norm) else 3
                found.append((match, depth, len(entry.name), {"k": "pe", "p": entry.path, "i": 0}))
            elif ext == ".ico":
                match = 0 if norm == key else 1 if len(norm) >= 3 and (norm in key or key in norm) \
                    else 2 if norm in ("logo", "icon", "app", "appicon", "favicon") else 4
                if match < 4:
                    found.append((match, depth, len(entry.name), {"k": "img", "p": entry.path, "i": 0}))
    exes_top = [f for f in found if f[3]["k"] == "pe" and f[1] <= 1]
    ranked = sorted(found, key=lambda f: f[:3])
    picks = [f[3] for f in ranked if f[0] < 3]
    if not picks and len(exes_top) == 1:
        picks = [exes_top[0][3]]  # 只有一個主程式時才採用，避免抓到無關圖示
    return picks[:limit]
