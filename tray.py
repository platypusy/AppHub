# -*- coding: utf-8 -*-
"""Windows 系統托盤與工作列進度整合：複用 pywebview 內建的 WinForms，無額外相依套件。

設計重點：
- 延遲載入 WinForms（不在 import 階段初始化 CLR，避免拖慢啟動時間）。
- 右鍵托盤圖示彈出 Win11 原生圓角現代浮窗（DWM 圓角與陰影、同步 AppHub 6 套配色與深淺色、
  內建彩色進度條與快捷「安裝 / 開啟」按鈕，開啟期間即時更新進度）。
- 有後台更新進行時，點擊視窗關閉按鈕自動收起到托盤繼續執行，並回收閒置工作集記憶體。
- 視窗可見時同步在 Windows 工作列圖示顯示進度條（ITaskbarList3）。
"""
import ctypes
import locale
import os
import sys
import threading
import winreg

import core

# WinForms 模組於首次需要時才延遲載入，降低啟動階段 import 耗時
_WF_LOADED = False
HAS_WINFORMS = False
System = None
SD = None
D2D = None
WF = None


def _ensure_winforms():
    global _WF_LOADED, HAS_WINFORMS, System, SD, D2D, WF
    if _WF_LOADED:
        return HAS_WINFORMS
    _WF_LOADED = True
    try:
        import clr
        clr.AddReference("System.Windows.Forms")
        clr.AddReference("System.Drawing")
        import System as _System
        import System.Drawing as _SD
        import System.Drawing.Drawing2D as _D2D
        import System.Windows.Forms as _WF
        System, SD, D2D, WF = _System, _SD, _D2D, _WF
        HAS_WINFORMS = True
    except Exception:
        HAS_WINFORMS = False
    return HAS_WINFORMS


# ================================================================ 配色同步（與 web/themes.js 對齊）
PALETTES = {
    "paper": {
        "light": {"bg": "#f4f3ef", "surface": "#ffffff", "surface2": "#f8f7f4", "hover": "#f0eee8", "line": "#e4e1d9", "text": "#24221e", "muted": "#6f6a60", "accent": "#c8591f"},
        "dark": {"bg": "#171614", "surface": "#211f1c", "surface2": "#272522", "hover": "#2c2a26", "line": "#36332e", "text": "#edeae3", "muted": "#aaa497", "accent": "#e9803f"},
    },
    "slate": {
        "light": {"bg": "#eff2f6", "surface": "#ffffff", "surface2": "#f6f8fa", "hover": "#e9edf2", "line": "#dce2e9", "text": "#1c2530", "muted": "#5c6a7a", "accent": "#3b67c9"},
        "dark": {"bg": "#12161c", "surface": "#1a2028", "surface2": "#20272f", "hover": "#262e38", "line": "#2f3843", "text": "#e6ebf1", "muted": "#9fadbc", "accent": "#79a2f2"},
    },
    "forest": {
        "light": {"bg": "#eff3ee", "surface": "#ffffff", "surface2": "#f6f8f4", "hover": "#e8eee5", "line": "#dbe3d7", "text": "#1e291f", "muted": "#5d6d5e", "accent": "#2f7d54"},
        "dark": {"bg": "#121713", "surface": "#1a211b", "surface2": "#202820", "hover": "#262f27", "line": "#303a31", "text": "#e6eee6", "muted": "#a0b0a1", "accent": "#66c591"},
    },
    "sakura": {
        "light": {"bg": "#f8f1f3", "surface": "#ffffff", "surface2": "#fbf6f7", "hover": "#f4e9ec", "line": "#ecdde1", "text": "#2e2226", "muted": "#77626a", "accent": "#c6456f"},
        "dark": {"bg": "#1a1416", "surface": "#241c1f", "surface2": "#2a2125", "hover": "#32272b", "line": "#3d3035", "text": "#f2e8eb", "muted": "#bba8af", "accent": "#f0799f"},
    },
    "ocean": {
        "light": {"bg": "#edf4f5", "surface": "#ffffff", "surface2": "#f4f9f9", "hover": "#e5f0f1", "line": "#d6e4e6", "text": "#172a2e", "muted": "#566e73", "accent": "#0f7f8c"},
        "dark": {"bg": "#0f1719", "surface": "#162124", "surface2": "#1b282b", "hover": "#213034", "line": "#2a3b3f", "text": "#e2eef0", "muted": "#98aeb2", "accent": "#4cc3d0"},
    },
    "graphite": {
        "light": {"bg": "#f1f1f1", "surface": "#ffffff", "surface2": "#f7f7f7", "hover": "#ececec", "line": "#e0e0e0", "text": "#1f1f1f", "muted": "#666666", "accent": "#3d3d3d"},
        "dark": {"bg": "#121212", "surface": "#1c1c1c", "surface2": "#232323", "hover": "#2a2a2a", "line": "#343434", "text": "#ececec", "muted": "#a8a8a8", "accent": "#d6d6d6"},
    },
}


def _system_dark():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            val, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
            return int(val) == 0
    except OSError:
        return False


def resolve_theme(settings):
    s = settings or {}
    mode = s.get("mode", "system")
    if mode not in ("light", "dark"):
        mode = "dark" if _system_dark() else "light"
    pal = PALETTES.get(s.get("palette", "paper"), PALETTES["paper"])[mode]
    accent = s.get("accent") or ""
    if not (isinstance(accent, str) and len(accent) == 7 and accent.startswith("#")):
        accent = pal["accent"]
    r, g, b = int(accent[1:3], 16), int(accent[3:5], 16), int(accent[5:7], 16)
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    on_accent = "#141414" if lum > 165 else "#ffffff"
    return {
        **pal,
        "mode": mode,
        "accent": accent,
        "on_accent": on_accent,
        "green": "#74c896" if mode == "dark" else "#2f7d4f",
        "amber": "#e6b95c" if mode == "dark" else "#96640a",
        "red": "#ee8d84" if mode == "dark" else "#b23a32",
    }


def _color(hex_str, alpha=255):
    return SD.Color.FromArgb(alpha, int(hex_str[1:3], 16), int(hex_str[3:5], 16), int(hex_str[5:7], 16))


def _apply_dwm_style(hwnd, dark, border_hex):
    try:
        dwm = ctypes.windll.dwmapi
        # Win11 原生圓角 (DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2)
        pref = ctypes.c_int(2)
        dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 33, ctypes.byref(pref), ctypes.sizeof(pref))
        # 深淺色模式 (DWMWA_USE_IMMERSIVE_DARK_MODE = 20)
        dm = ctypes.c_int(1 if dark else 0)
        dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 20, ctypes.byref(dm), ctypes.sizeof(dm))
        # 原生細邊框顏色 (DWMWA_BORDER_COLOR = 34, COLORREF = 0x00BBGGRR)
        r, g, b = int(border_hex[1:3], 16), int(border_hex[3:5], 16), int(border_hex[5:7], 16)
        cref = ctypes.c_uint32((b << 16) | (g << 8) | r)
        dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 34, ctypes.byref(cref), ctypes.sizeof(cref))
    except Exception:
        pass


# ================================================================ 多語系托盤文案
TRAY_I18N = {
    "zh-Hant": {
        "idle": "目前沒有後台更新任務",
        "running": "後台更新中 {done}/{total} · {pct}%",
        "single": "更新中：{name} · {pct}%",
        "done_ready": "已完成 {done} 項，{ready} 個待安裝",
        "done_all": "後台更新已完成（{done} 項）",
        "done_err": "已完成 {done} 項，{failed} 項失敗",
        "pill_idle": "待命", "pill_running": "{pct}%", "pill_ready": "{ready} 待安裝", "pill_done": "已完成", "pill_err": "{failed} 失敗",
        "st_queued": "排隊等待中", "st_resolving": "讀取發行版…",
        "st_downloading": "下載中 {pct}% ({d}/{t})", "st_downloading_u": "下載中 {d}",
        "st_verifying": "核對 SHA-256…", "st_extracting": "解壓到新資料夾…",
        "st_ready_install": "已就緒，可執行安裝程式", "st_ready_reveal": "已下載完成",
        "st_installing": "安裝程式執行中…", "st_done": "已完成", "st_cancelled": "已取消", "st_error": "更新失敗",
        "act_install": "安裝", "act_open": "開啟",
        "more": "檢視全部 {n} 個項目…",
        "open": "開啟 AppHub", "hide": "收起到托盤", "progress": "進度", "cancel": "取消", "quit": "結束",
        "tip_bg": "AppHub 已轉入後台繼續更新，右鍵托盤圖示可隨時檢視進度。",
        "tip_done_all": "後台更新已完成：{done} 個軟體已更新。",
        "tip_done_ready": "後台更新就緒：{done} 個已完成，{ready} 個安裝程式待確認安裝。",
        "tip_done_err": "後台更新結束：{done} 個成功，{ready} 個待安裝，{failed} 個失敗。",
        "tt_idle": "AppHub", "tt_running": "AppHub 更新中 {done}/{total} ({pct}%)", "tt_ready": "AppHub：{ready} 個更新待安裝",
    },
    "zh-Hans": {
        "idle": "当前没有后台更新任务",
        "running": "后台更新中 {done}/{total} · {pct}%",
        "single": "更新中：{name} · {pct}%",
        "done_ready": "已完成 {done} 项，{ready} 个待安装",
        "done_all": "后台更新已完成（{done} 项）",
        "done_err": "已完成 {done} 项，{failed} 项失败",
        "pill_idle": "空闲", "pill_running": "{pct}%", "pill_ready": "{ready} 待安装", "pill_done": "已完成", "pill_err": "{failed} 失败",
        "st_queued": "排队等待中", "st_resolving": "读取发行版…",
        "st_downloading": "下载中 {pct}% ({d}/{t})", "st_downloading_u": "下载中 {d}",
        "st_verifying": "核对 SHA-256…", "st_extracting": "解压到新文件夹…",
        "st_ready_install": "已就绪，可运行安装程序", "st_ready_reveal": "已下载完成",
        "st_installing": "安装程序运行中…", "st_done": "已完成", "st_cancelled": "已取消", "st_error": "更新失败",
        "act_install": "安装", "act_open": "打开",
        "more": "查看全部 {n} 个项目…",
        "open": "打开 AppHub", "hide": "收起到托盘", "progress": "进度", "cancel": "取消", "quit": "退出",
        "tip_bg": "AppHub 已转入后台继续更新，右键托盘图标可随时查看进度。",
        "tip_done_all": "后台更新已完成：{done} 个软件已更新。",
        "tip_done_ready": "后台更新就绪：{done} 个已完成，{ready} 个安装程序待确认安装。",
        "tip_done_err": "后台更新结束：{done} 个成功，{ready} 个待安装，{failed} 个失败。",
        "tt_idle": "AppHub", "tt_running": "AppHub 更新中 {done}/{total} ({pct}%)", "tt_ready": "AppHub：{ready} 个更新待安装",
    },
    "en": {
        "idle": "No background updates running",
        "running": "Updating {done}/{total} · {pct}%",
        "single": "Updating {name} · {pct}%",
        "done_ready": "{done} completed, {ready} ready to install",
        "done_all": "Background updates done ({done})",
        "done_err": "{done} completed, {failed} failed",
        "pill_idle": "Idle", "pill_running": "{pct}%", "pill_ready": "{ready} ready", "pill_done": "Done", "pill_err": "{failed} failed",
        "st_queued": "Queued", "st_resolving": "Checking release…",
        "st_downloading": "Downloading {pct}% ({d}/{t})", "st_downloading_u": "Downloading {d}",
        "st_verifying": "Verifying SHA-256…", "st_extracting": "Extracting…",
        "st_ready_install": "Verified and ready to install", "st_ready_reveal": "Downloaded",
        "st_installing": "Installer running…", "st_done": "Done", "st_cancelled": "Cancelled", "st_error": "Failed",
        "act_install": "Install", "act_open": "Open",
        "more": "View all {n} items…",
        "open": "Open AppHub", "hide": "To tray", "progress": "Details", "cancel": "Cancel", "quit": "Exit",
        "tip_bg": "AppHub is updating in the background. Right-click the tray icon to check progress.",
        "tip_done_all": "Background updates finished: {done} app(s) updated.",
        "tip_done_ready": "Updates ready: {done} completed, {ready} installer(s) ready to run.",
        "tip_done_err": "Updates finished: {done} done, {ready} ready, {failed} failed.",
        "tt_idle": "AppHub", "tt_running": "AppHub updating {done}/{total} ({pct}%)", "tt_ready": "AppHub: {ready} update(s) ready",
    },
    "ja": {
        "idle": "バックグラウンド更新はありません",
        "running": "更新中 {done}/{total} · {pct}%",
        "single": "更新中：{name} · {pct}%",
        "done_ready": "{done} 件完了、{ready} 件インストール待ち",
        "done_all": "バックグラウンド更新完了（{done} 件）",
        "done_err": "{done} 件完了、{failed} 件失敗",
        "pill_idle": "待機", "pill_running": "{pct}%", "pill_ready": "{ready} 待機", "pill_done": "完了", "pill_err": "{failed} 失敗",
        "st_queued": "待機中", "st_resolving": "リリース確認中…",
        "st_downloading": "ダウンロード中 {pct}% ({d}/{t})", "st_downloading_u": "ダウンロード中 {d}",
        "st_verifying": "SHA-256 確認中…", "st_extracting": "展開中…",
        "st_ready_install": "検証済み・インストール可能", "st_ready_reveal": "ダウンロード完了",
        "st_installing": "インストーラー実行中…", "st_done": "完了", "st_cancelled": "中止", "st_error": "失敗",
        "act_install": "実行", "act_open": "開く",
        "more": "全 {n} 件を表示…",
        "open": "AppHub を開く", "hide": "トレイへ", "progress": "進捗", "cancel": "中止", "quit": "終了",
        "tip_bg": "バックグラウンドで更新を続けます。トレイアイコンを右クリックして進捗を確認できます。",
        "tip_done_all": "バックグラウンド更新が完了しました（{done} 件）。",
        "tip_done_ready": "更新準備完了：{done} 件完了、{ready} 件のインストーラーが待機中です。",
        "tip_done_err": "更新終了：{done} 件完了、{ready} 件待機中、{failed} 件失敗。",
        "tt_idle": "AppHub", "tt_running": "AppHub 更新中 {done}/{total} ({pct}%)", "tt_ready": "AppHub：{ready} 件インストール待ち",
    },
    "fr": {
        "idle": "Aucune mise à jour en cours",
        "running": "Mise à jour {done}/{total} · {pct}%",
        "single": "Mise à jour : {name} · {pct}%",
        "done_ready": "{done} terminées, {ready} à installer",
        "done_all": "Mises à jour terminées ({done})",
        "done_err": "{done} réussies, {failed} échouées",
        "pill_idle": "Inactif", "pill_running": "{pct}%", "pill_ready": "{ready} prêt(s)", "pill_done": "Terminé", "pill_err": "{failed} échec",
        "st_queued": "En attente", "st_resolving": "Recherche…",
        "st_downloading": "Téléchargement {pct}% ({d}/{t})", "st_downloading_u": "Téléchargement {d}",
        "st_verifying": "Vérification SHA-256…", "st_extracting": "Extraction…",
        "st_ready_install": "Prêt à installer", "st_ready_reveal": "Téléchargé",
        "st_installing": "Installation en cours…", "st_done": "Terminé", "st_cancelled": "Annulé", "st_error": "Échec",
        "act_install": "Installer", "act_open": "Ouvrir",
        "more": "Voir les {n} éléments…",
        "open": "Ouvrir AppHub", "hide": "Réduire", "progress": "Détails", "cancel": "Annuler", "quit": "Quitter",
        "tip_bg": "AppHub continue les mises à jour en arrière-plan. Faites un clic droit sur l’icône pour voir la progression.",
        "tip_done_all": "Mises à jour terminées : {done} application(s) mise(s) à jour.",
        "tip_done_ready": "Prêt : {done} terminée(s), {ready} installateur(s) prêt(s).",
        "tip_done_err": "Terminé : {done} réussie(s), {ready} prête(s), {failed} échouée(s).",
        "tt_idle": "AppHub", "tt_running": "AppHub {done}/{total} ({pct}%)", "tt_ready": "AppHub : {ready} à installer",
    },
    "ru": {
        "idle": "Фоновых обновлений нет",
        "running": "Обновление {done}/{total} · {pct}%",
        "single": "Обновление: {name} · {pct}%",
        "done_ready": "Готово {done}, к установке {ready}",
        "done_all": "Фоновые обновления завершены ({done})",
        "done_err": "Успешно {done}, с ошибкой {failed}",
        "pill_idle": "Ожидание", "pill_running": "{pct}%", "pill_ready": "{ready} готово", "pill_done": "Готово", "pill_err": "{failed} ош.",
        "st_queued": "В очереди", "st_resolving": "Поиск релиза…",
        "st_downloading": "Загрузка {pct}% ({d}/{t})", "st_downloading_u": "Загрузка {d}",
        "st_verifying": "Проверка SHA-256…", "st_extracting": "Распаковка…",
        "st_ready_install": "Проверено, готово к установке", "st_ready_reveal": "Скачано",
        "st_installing": "Запущен установщик…", "st_done": "Готово", "st_cancelled": "Отменено", "st_error": "Ошибка",
        "act_install": "Установ.", "act_open": "Открыть",
        "more": "Показать все ({n})…",
        "open": "Открыть AppHub", "hide": "В трей", "progress": "Детали", "cancel": "Отмена", "quit": "Выход",
        "tip_bg": "AppHub продолжает обновление в фоне. Нажмите ПКМ на значок в трее, чтобы увидеть прогресс.",
        "tip_done_all": "Фоновые обновления завершены: обновлено {done}.",
        "tip_done_ready": "Готово: {done} выполнено, {ready} установщик(ов) ждут запуска.",
        "tip_done_err": "Завершено: {done} успешно, {ready} готово, {failed} с ошибкой.",
        "tt_idle": "AppHub", "tt_running": "AppHub: {done}/{total} ({pct}%)", "tt_ready": "AppHub: {ready} к установке",
    },
}


def _fmt_size(n):
    if not n:
        return "?"
    if n >= 1048576:
        return f"{n / 1048576:.1f} MB"
    return f"{max(1, round(n / 1024))} KB"


def _resolve_lang(setting):
    if setting in TRAY_I18N:
        return setting
    loc = ""
    try:
        loc = (locale.getlocale()[0] or "").lower()
    except Exception:
        pass
    if "chinese" in loc or loc.startswith("zh"):
        return "zh-Hant" if any(k in loc for k in ("tw", "hk", "mo", "hant", "traditional")) else "zh-Hans"
    short = loc.split("_")[0].split("-")[0]
    return short if short in TRAY_I18N else "en"


def format_tooltip(snap, lang="zh-Hans"):
    tr = TRAY_I18N.get(lang, TRAY_I18N["en"])
    if snap.get("running") and snap.get("total"):
        text = tr["tt_running"].format(done=snap["done"], total=snap["total"], pct=snap["percent"])
    elif snap.get("counts", {}).get("ready"):
        text = tr["tt_ready"].format(ready=snap["counts"]["ready"])
    else:
        text = tr["tt_idle"]
    return text[:63]


def format_entry_detail(entry, lang="zh-Hans"):
    tr = TRAY_I18N.get(lang, TRAY_I18N["en"])
    st = entry.get("stage", "queued")
    if st == "downloading":
        if entry.get("total"):
            return tr["st_downloading"].format(pct=entry.get("percent", 0), d=_fmt_size(entry.get("received")), t=_fmt_size(entry.get("total")))
        return tr["st_downloading_u"].format(d=_fmt_size(entry.get("received")))
    if st == "ready":
        return tr["st_ready_install"] if entry.get("action") == "install" else tr["st_ready_reveal"]
    if st in ("extracted", "placed", "installed", "revealed"):
        return tr["st_done"]
    return tr.get("st_" + st, st)


def format_entry_label(entry, lang="zh-Hans"):
    st = entry.get("stage", "queued")
    glyph = {
        "queued": "⋯", "resolving": "⏳", "downloading": "↓", "verifying": "⏳", "extracting": "⚙",
        "ready": "▶" if entry.get("action") == "install" else "📁",
        "installing": "⚙", "extracted": "✓", "placed": "✓", "installed": "✓", "revealed": "✓",
        "cancelled": "○", "error": "×",
    }.get(st, "•")
    tag = f" ({entry['tag']})" if entry.get("tag") else ""
    name = (entry.get("name") or "")[:28]
    return f"{glyph} {name}{tag} — {format_entry_detail(entry, lang)}"


# ================================================================ 工作列進度條 (ITaskbarList3)
class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8)]


def _guid(s):
    parts = s.strip("{}").split("-")
    d4 = bytes.fromhex(parts[3] + parts[4])
    return _GUID(int(parts[0], 16), int(parts[1], 16), int(parts[2], 16), (ctypes.c_ubyte * 8)(*d4))


class _TaskbarProgress:
    """可選的 Windows 工作列圖示進度條；失敗時靜默降級。"""
    TBPF_NOPROGRESS = 0
    TBPF_NORMAL = 2

    def __init__(self):
        self._ptr = ctypes.c_void_p()
        self._ready = False
        try:
            ole32 = ctypes.windll.ole32
            ole32.CoInitializeEx(None, 2)
            clsid = _guid("56FDF344-FD6D-11D0-958A-006097C9A090")
            iid = _guid("EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF")
            if ole32.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(self._ptr)) == 0 and self._ptr.value:
                vtable = ctypes.cast(self._ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                hr_init = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtable[3])
                if hr_init(self._ptr) == 0:
                    self._set_val = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint64, ctypes.c_uint64)(vtable[9])
                    self._set_state = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int)(vtable[10])
                    self._ready = True
        except Exception:
            self._ready = False

    def set(self, hwnd, percent=None):
        if not self._ready or not hwnd:
            return
        try:
            if percent is None:
                self._set_state(self._ptr, ctypes.c_void_p(hwnd), self.TBPF_NOPROGRESS)
            else:
                self._set_state(self._ptr, ctypes.c_void_p(hwnd), self.TBPF_NORMAL)
                self._set_val(self._ptr, ctypes.c_void_p(hwnd), int(max(0, min(100, percent))), 100)
        except Exception:
            pass


# ================================================================ Win11 現代圓角托盤浮窗
def _rounded_path(rect, radius):
    p = D2D.GraphicsPath()
    r = max(1, min(radius, rect.Width // 2, rect.Height // 2))
    d = r * 2
    p.AddArc(rect.X, rect.Y, d, d, 180, 90)
    p.AddArc(rect.Right - d, rect.Y, d, d, 270, 90)
    p.AddArc(rect.Right - d, rect.Bottom - d, d, d, 0, 90)
    p.AddArc(rect.X, rect.Bottom - d, d, d, 90, 90)
    p.CloseFigure()
    return p


def _fill_round(g, rect, radius, color):
    if rect.Width <= 0 or rect.Height <= 0:
        return
    path = _rounded_path(rect, radius)
    brush = SD.SolidBrush(color)
    try:
        g.FillPath(brush, path)
    finally:
        brush.Dispose()
        path.Dispose()


def _stroke_round(g, rect, radius, color, width=1.0):
    if rect.Width <= 0 or rect.Height <= 0:
        return
    path = _rounded_path(rect, radius)
    pen = SD.Pen(color, width)
    try:
        g.DrawPath(pen, path)
    finally:
        pen.Dispose()
        path.Dispose()


def _draw_text(g, text, font, color, rect, fmt):
    br = SD.SolidBrush(color)
    try:
        g.DrawString(text, font, br, rect, fmt)
    finally:
        br.Dispose()


def _draw_line(g, color, x1, y1, x2, y2):
    pen = SD.Pen(color, 1.0)
    try:
        g.DrawLine(pen, x1, y1, x2, y2)
    finally:
        pen.Dispose()


def _fill_dot(g, color, x, y, w, h):
    br = SD.SolidBrush(color)
    try:
        g.FillEllipse(br, x, y, w, h)
    finally:
        br.Dispose()


def _create_flyout_class():
    class _TrayFlyout(WF.Form):
        """Win11 原生圓角托盤浮窗：支援深淺色同步、即時進度條與單擊動作按鈕。"""

        def __init__(self, controller):
            super().__init__()
            self._ctrl = controller
            self.FormBorderStyle = getattr(WF.FormBorderStyle, "None")
            self.ShowInTaskbar = False
            self.TopMost = True
            self.StartPosition = WF.FormStartPosition.Manual
            self.KeyPreview = True
            self.DoubleBuffered = True
            self._scale = 1.0
            self._hit_rects = []
            self._hover_idx = -1
            self._snap = controller._updater.queue_state()
            self._single = controller._updater.state()
            self._theme = resolve_theme(controller._hub.data.get("settings"))
            self.Paint += self._on_paint
            self.MouseMove += self._on_mouse_move
            self.MouseLeave += self._on_mouse_leave
            self.MouseClick += self._on_mouse_click
            self.Deactivate += self._on_deactivate
            self.KeyDown += self._on_key_down

        def _s(self, v):
            return max(1, int(round(v * self._scale)))

        def _refresh_dpi(self):
            try:
                g = self.CreateGraphics()
                try:
                    self._scale = max(1.0, g.DpiX / 96.0)
                finally:
                    g.Dispose()
            except Exception:
                self._scale = 1.0

        def _measure_layout(self):
            s = self._s
            w = s(344)
            pad = s(14)
            snap, single = self._snap, self._single
            items = snap.get("items") or []
            has_bar = bool(snap.get("running") or snap.get("total") or single.get("stage") in ("downloading", "installing", "extracting"))
            header_h = s(68 if has_bar else 54)
            shown = items[:6]
            list_h = (len(shown) * s(48) + s(12)) if shown else 0
            more_h = s(28) if len(items) > len(shown) else 0
            foot_h = s(50)
            total_h = pad + header_h + (list_h + more_h + s(1) if shown else 0) + s(1) + foot_h
            return w, total_h, pad, header_h, shown, more_h, foot_h

        def update_data(self, snap, single=None, reposition=False, anchor=None):
            self._snap = snap
            self._single = single if single is not None else self._ctrl._updater.state()
            self._theme = resolve_theme(self._ctrl._hub.data.get("settings"))
            self._refresh_dpi()
            w, h, *_ = self._measure_layout()
            old_bottom = self.Bottom
            size_changed = (self.Width != w or self.Height != h)
            if size_changed:
                self.ClientSize = SD.Size(w, h)
                if not reposition and self.Visible:
                    self.Top = max(8, old_bottom - h)
            self.BackColor = _color(self._theme["surface"])
            if self.IsHandleCreated:
                _apply_dwm_style(int(self.Handle.ToInt64()), self._theme["mode"] == "dark", self._theme["line"])
            if reposition:
                pt = anchor if anchor is not None else WF.Cursor.Position
                area = WF.Screen.FromPoint(pt).WorkingArea
                margin = self._s(10)
                x = max(area.Left + margin, min(pt.X - w // 2, area.Right - w - margin))
                y = pt.Y - h - margin
                if y < area.Top + margin:
                    y = min(area.Bottom - h - margin, pt.Y + margin)
                y = max(area.Top + margin, min(y, area.Bottom - h - margin))
                self.Location = SD.Point(int(x), int(y))
            self.Invalidate()

        def popup_at(self, pt=None):
            self._hover_idx = -1
            self.update_data(self._ctrl._updater.queue_state(), self._ctrl._updater.state(), reposition=True, anchor=pt)
            if not self.Visible:
                self.Show()
            _apply_dwm_style(int(self.Handle.ToInt64()), self._theme["mode"] == "dark", self._theme["line"])
            self.Activate()

        def _on_deactivate(self, _s, _e):
            self.Hide()

        def _on_key_down(self, _s, e):
            if e.KeyCode == WF.Keys.Escape:
                self.Hide()

        def _on_mouse_move(self, _s, e):
            idx = -1
            for i, (rect, _cb, _kind) in enumerate(self._hit_rects):
                if rect.Contains(e.X, e.Y):
                    idx = i
                    break
            if idx != self._hover_idx:
                self._hover_idx = idx
                self.Cursor = WF.Cursors.Hand if idx >= 0 else WF.Cursors.Default
                self.Invalidate()

        def _on_mouse_leave(self, _s, _e):
            if self._hover_idx != -1:
                self._hover_idx = -1
                self.Cursor = WF.Cursors.Default
                self.Invalidate()

        def _on_mouse_click(self, _s, e):
            if e.Button != WF.MouseButtons.Left:
                return
            for rect, cb, _kind in self._hit_rects:
                if rect.Contains(e.X, e.Y):
                    self.Hide()
                    threading.Thread(target=cb, daemon=True).start()
                    return

        def _on_paint(self, _s, e):
            g = e.Graphics
            g.SmoothingMode = D2D.SmoothingMode.AntiAlias
            g.TextRenderingHint = SD.Text.TextRenderingHint.ClearTypeGridFit
            th = self._theme
            s = self._s
            tr = self._ctrl._tr
            lang = self._ctrl._lang()
            snap, single = self._snap, self._single
            counts = snap.get("counts") or {}
            w, h, pad, header_h, shown, more_h, foot_h = self._measure_layout()
            self._hit_rects = []

            c_surface = _color(th["surface"])
            c_surface2 = _color(th["surface2"])
            c_hover = _color(th["hover"])
            c_line = _color(th["line"])
            c_text = _color(th["text"])
            c_muted = _color(th["muted"])
            c_accent = _color(th["accent"])
            c_on_acc = _color(th["on_accent"])
            c_green = _color(th["green"])
            c_amber = _color(th["amber"])
            c_red = _color(th["red"])

            g.Clear(c_surface)
            font_name = "Microsoft YaHei UI"
            f_title = SD.Font(font_name, 10.5, SD.FontStyle.Bold)
            f_sub = SD.Font(font_name, 8.6, SD.FontStyle.Regular)
            f_item = SD.Font(font_name, 9.0, SD.FontStyle.Bold)
            f_small = SD.Font(font_name, 8.0, SD.FontStyle.Regular)
            f_btn = SD.Font(font_name, 8.8, SD.FontStyle.Regular)
            f_btn_b = SD.Font(font_name, 8.8, SD.FontStyle.Bold)
            sf = SD.StringFormat(SD.StringFormatFlags.NoWrap)
            sf.Trimming = SD.StringTrimming.EllipsisCharacter
            sf_c = SD.StringFormat(SD.StringFormatFlags.NoWrap)
            sf_c.Alignment = SD.StringAlignment.Center
            sf_c.LineAlignment = SD.StringAlignment.Center

            try:
                # ---- 1. 標題與總進度區
                y = pad
                # 品牌小徽章
                mark = SD.Rectangle(pad, y + s(2), s(18), s(18))
                _fill_round(g, mark, s(5), c_accent)
                _draw_text(g, "AppHub", f_title, c_text, SD.RectangleF(pad + s(25), y, s(120), s(22)), sf)
                _draw_text(g, f"v{core.APP_VERSION}", f_small, c_muted, SD.RectangleF(pad + s(90), y + s(4), s(60), s(18)), sf)

                # 右側狀態徽章
                if snap.get("running") and snap.get("total"):
                    pill_text, pill_bg, pill_fg = tr("pill_running", pct=snap["percent"]), c_accent, c_on_acc
                    summary = tr("running", done=snap["done"], total=snap["total"], pct=snap["percent"])
                    bar_pct = snap["percent"]
                elif single.get("stage") in ("downloading", "installing", "extracting"):
                    pct = round(single["received"] * 100 / single["total"]) if single.get("total") else 0
                    pill_text, pill_bg, pill_fg = tr("pill_running", pct=pct), c_accent, c_on_acc
                    summary = tr("single", name=(single.get("name") or "")[:18], pct=pct)
                    bar_pct = pct
                elif snap.get("total"):
                    if counts.get("ready"):
                        pill_text, pill_bg, pill_fg = tr("pill_ready", ready=counts["ready"]), c_amber, _color("#ffffff")
                        summary = tr("done_ready", done=counts.get("completed", 0), ready=counts["ready"])
                    elif counts.get("failed"):
                        pill_text, pill_bg, pill_fg = tr("pill_err", failed=counts["failed"]), c_red, _color("#ffffff")
                        summary = tr("done_err", done=counts.get("completed", 0), failed=counts["failed"])
                    else:
                        pill_text, pill_bg, pill_fg = tr("pill_done"), c_green, _color("#ffffff")
                        summary = tr("done_all", done=counts.get("completed", 0))
                    bar_pct = snap.get("percent", 100)
                else:
                    pill_text, pill_bg, pill_fg = tr("pill_idle"), c_surface2, c_muted
                    summary = tr("idle")
                    bar_pct = None

                pw = max(s(52), int(g.MeasureString(pill_text, f_small).Width) + s(16))
                pill_rect = SD.Rectangle(w - pad - pw, y + s(1), pw, s(20))
                _fill_round(g, pill_rect, s(10), pill_bg)
                _draw_text(g, pill_text, f_small, pill_fg, SD.RectangleF(pill_rect.X, pill_rect.Y, pill_rect.Width, pill_rect.Height), sf_c)
                _draw_text(g, summary, f_sub, c_muted, SD.RectangleF(pad, y + s(27), w - pad * 2, s(18)), sf)

                if bar_pct is not None:
                    track = SD.Rectangle(pad, y + s(50), w - pad * 2, s(6))
                    _fill_round(g, track, s(3), c_line)
                    fw = max(s(6), int(track.Width * max(0, min(100, bar_pct)) / 100)) if bar_pct > 0 else 0
                    if fw:
                        _fill_round(g, SD.Rectangle(track.X, track.Y, fw, track.Height), s(3), c_accent)

                y = pad + header_h

                # ---- 2. 逐項更新清單
                if shown:
                    _draw_line(g, c_line, pad, y, w - pad, y)
                    y += s(7)
                    for entry in shown:
                        row_rect = SD.Rectangle(s(8), y, w - s(16), s(44))
                        st = entry["stage"]
                        iid = entry["item_id"]
                        dot_color = c_green if st in ("extracted", "placed", "installed", "revealed") else c_amber if st == "ready" else c_red if st == "error" else c_accent if st in ("downloading", "resolving", "verifying", "extracting", "installing") else c_muted

                        # 動作按鈕或可點擊整列
                        btn_label = tr("act_install") if (st == "ready" and entry.get("action") == "install") else tr("act_open") if (st in ("ready", "extracted", "placed", "installed", "revealed")) else ""
                        hit_idx_row = -1
                        if btn_label:
                            bw = max(s(48), int(g.MeasureString(btn_label, f_small).Width) + s(16))
                            btn_rect = SD.Rectangle(row_rect.Right - bw - s(6), row_rect.Y + s(10), bw, s(24))
                            cb = (lambda i=iid: self._ctrl._updater.run_queue_item(i)) if st == "ready" else (lambda i=iid: self._ctrl._updater.reveal_queue_item(i))
                            hit_idx_btn = len(self._hit_rects)
                            self._hit_rects.append((btn_rect, cb, "row_btn"))
                            text_right = btn_rect.Left - s(8)
                        else:
                            if st == "error":
                                hit_idx_row = len(self._hit_rects)
                                self._hit_rects.append((row_rect, lambda: self._ctrl.show_window(open_queue=True), "row"))
                            text_right = row_rect.Right - s(8)
                            btn_rect, hit_idx_btn = None, -1

                        if hit_idx_row >= 0 and hit_idx_row == self._hover_idx:
                            _fill_round(g, row_rect, s(8), c_hover)
                        else:
                            _fill_round(g, row_rect, s(8), c_surface2)

                        # 狀態色點
                        _fill_dot(g, dot_color, row_rect.X + s(10), row_rect.Y + s(13), s(8), s(8))

                        # 名稱 + 版本 + 副標題
                        tx = row_rect.X + s(26)
                        tw = max(s(60), text_right - tx)
                        title = entry.get("name") or ""
                        if entry.get("tag"):
                            title = f"{title}  {entry['tag']}"
                        _draw_text(g, title, f_item, c_text, SD.RectangleF(tx, row_rect.Y + s(5), tw, s(18)), sf)
                        _draw_text(g, format_entry_detail(entry, lang), f_small, c_red if st == "error" else c_muted, SD.RectangleF(tx, row_rect.Y + s(23), tw, s(15)), sf)

                        if st == "downloading":
                            bar = SD.Rectangle(tx, row_rect.Bottom - s(5), tw, s(3))
                            _fill_round(g, bar, s(2), c_line)
                            pct = entry.get("percent", 0) if entry.get("total") else 30
                            bw_p = max(s(4), int(bar.Width * max(0, min(100, pct)) / 100))
                            _fill_round(g, SD.Rectangle(bar.X, bar.Y, bw_p, bar.Height), s(2), c_accent)

                        if btn_rect is not None:
                            hovered = (hit_idx_btn == self._hover_idx)
                            if st == "ready" and entry.get("action") == "install":
                                _fill_round(g, btn_rect, s(6), _color(th["accent"], 220 if hovered else 255))
                                _draw_text(g, btn_label, f_small, c_on_acc, SD.RectangleF(btn_rect.X, btn_rect.Y, btn_rect.Width, btn_rect.Height), sf_c)
                            else:
                                _fill_round(g, btn_rect, s(6), c_hover if hovered else c_surface)
                                _stroke_round(g, btn_rect, s(6), c_line, 1.0)
                                _draw_text(g, btn_label, f_small, c_text, SD.RectangleF(btn_rect.X, btn_rect.Y, btn_rect.Width, btn_rect.Height), sf_c)
                        y += s(48)

                    if more_h:
                        m_rect = SD.Rectangle(s(8), y, w - s(16), s(24))
                        m_idx = len(self._hit_rects)
                        self._hit_rects.append((m_rect, lambda: self._ctrl.show_window(open_queue=True), "more"))
                        if m_idx == self._hover_idx:
                            _fill_round(g, m_rect, s(6), c_hover)
                        _draw_text(g, tr("more", n=len(snap["items"])), f_small, c_accent, SD.RectangleF(m_rect.X, m_rect.Y, m_rect.Width, m_rect.Height), sf_c)
                        y += more_h
                    y += s(5)

                # ---- 3. 底部快捷操作列
                _draw_line(g, c_line, pad, y, w - pad, y)
                fy = y + s(9)
                fh = s(32)
                btns = []
                if self._ctrl._hidden:
                    btns.append((tr("open"), lambda: self._ctrl.show_window(False), "primary"))
                else:
                    btns.append((tr("hide"), lambda: self._ctrl.hide_to_tray(False), "normal"))
                if snap.get("total"):
                    btns.append((tr("progress"), lambda: self._ctrl.show_window(True), "normal"))
                if snap.get("running"):
                    btns.append((tr("cancel"), self._ctrl._updater.cancel_queue, "normal"))
                btns.append((tr("quit"), self._ctrl.quit_app, "danger"))

                gap = s(6)
                avail = w - pad * 2 - gap * (len(btns) - 1)
                weights = [1.5 if i == 0 else 1.0 for i in range(len(btns))]
                wsum = sum(weights)
                bx = pad
                for i, (label, cb, style) in enumerate(btns):
                    bw = int(avail * weights[i] / wsum) if i < len(btns) - 1 else (w - pad - bx)
                    rect = SD.Rectangle(bx, fy, bw, fh)
                    h_idx = len(self._hit_rects)
                    self._hit_rects.append((rect, cb, style))
                    hovered = (h_idx == self._hover_idx)
                    if style == "primary":
                        _fill_round(g, rect, s(7), _color(th["accent"], 220 if hovered else 255))
                        fg, font = c_on_acc, f_btn_b
                    else:
                        _fill_round(g, rect, s(7), c_hover if hovered else c_surface2)
                        _stroke_round(g, rect, s(7), c_line, 1.0)
                        fg = c_red if style == "danger" else c_text
                        font = f_btn
                    _draw_text(g, label, font, fg, SD.RectangleF(rect.X, rect.Y, rect.Width, rect.Height), sf_c)
                    bx += bw + gap
            finally:
                for obj in (f_title, f_sub, f_item, f_small, f_btn, f_btn_b, sf, sf_c):
                    obj.Dispose()

    return _TrayFlyout


# ================================================================ 系統托盤控制器
class TrayController:
    def __init__(self, hub, updater):
        self._hub = hub
        self._updater = updater
        self._window = None
        self._notify = None
        self._flyout = None
        self._icon = None
        self._taskbar = None
        self._force_quit = False
        self._hidden = False
        self._notified_bg = False
        self._disposed = False
        self._lock = threading.Lock()

    def _lang(self):
        return _resolve_lang(self._hub.data.get("settings", {}).get("language", "zh-Hans"))

    def _tr(self, key, **kw):
        lang = self._lang()
        text = TRAY_I18N.get(lang, TRAY_I18N["en"]).get(key, key)
        return text.format(**kw) if kw else text

    def attach(self, window):
        self._window = window
        self._updater.on_progress = self.update_progress
        self._updater.on_queue_done = self.on_queue_done
        window.events.shown += self._on_shown
        window.events.closing += self.on_closing

    def _ui(self, fn):
        if not self._window or self._disposed or not _ensure_winforms():
            return
        native = getattr(self._window, "native", None)
        if not native:
            return
        try:
            if native.IsDisposed:
                return
            if native.InvokeRequired:
                native.BeginInvoke(System.Action(fn))
            else:
                fn()
        except Exception:
            pass

    def _load_icon(self):
        for path in (os.path.join(core.RES_DIR, "apphub.ico"), os.path.join(core.APP_DIR, "apphub.ico")):
            if os.path.isfile(path):
                try:
                    return SD.Icon(path)
                except Exception:
                    pass
        if core.FROZEN:
            try:
                return SD.Icon.ExtractAssociatedIcon(sys.executable)
            except Exception:
                pass
        return SD.SystemIcons.Application

    def _on_shown(self):
        if not _ensure_winforms():
            return

        def setup():
            if self._notify is not None or self._disposed:
                return
            self._taskbar = _TaskbarProgress()
            self._icon = self._load_icon()
            Flyout = _create_flyout_class()
            self._flyout = Flyout(self)
            ni = WF.NotifyIcon()
            ni.Icon = self._icon
            ni.Text = "AppHub"
            ni.MouseUp += self._on_tray_mouse_up
            ni.DoubleClick += self._on_tray_activate
            ni.BalloonTipClicked += self._on_balloon_click
            ni.Visible = True
            self._notify = ni
            self._sync_ui(self._updater.queue_state())
        self._ui(setup)

    def _on_tray_mouse_up(self, _s, args):
        if args.Button == WF.MouseButtons.Right:
            if self._flyout is not None:
                if self._flyout.Visible:
                    self._flyout.Hide()
                else:
                    self._flyout.popup_at(WF.Cursor.Position)
        elif args.Button == WF.MouseButtons.Left:
            if self._flyout is not None and self._flyout.Visible:
                self._flyout.Hide()
            self.show_window()

    def _on_tray_activate(self, _s, _e):
        self.show_window()

    def _on_balloon_click(self, _s, _e):
        self.show_window(open_queue=True)

    def _sync_ui(self, snap):
        if self._notify is not None:
            try:
                self._notify.Text = format_tooltip(snap, self._lang())
            except Exception:
                pass
        if self._flyout is not None and self._flyout.Visible:
            try:
                self._flyout.update_data(snap, self._updater.state(), reposition=False)
            except Exception:
                pass
        if self._taskbar is not None and self._window is not None:
            native = getattr(self._window, "native", None)
            if native and not native.IsDisposed:
                try:
                    hwnd = int(native.Handle.ToInt64())
                    self._taskbar.set(hwnd, snap["percent"] if snap["running"] and not self._hidden else None)
                except Exception:
                    pass

    def update_progress(self, snap):
        if not snap.get("running"):
            self._notified_bg = False
        self._ui(lambda: self._sync_ui(snap))

    def on_queue_done(self, snap):
        counts = snap["counts"]
        if counts["failed"]:
            msg = self._tr("tip_done_err", done=counts["completed"], ready=counts["ready"], failed=counts["failed"])
        elif counts["ready"]:
            msg = self._tr("tip_done_ready", done=counts["completed"], ready=counts["ready"])
        else:
            msg = self._tr("tip_done_all", done=counts["completed"])

        def notify():
            self._sync_ui(snap)
            if self._notify is not None and (self._hidden or counts["completed"] or counts["ready"] or counts["failed"]):
                try:
                    icon = WF.ToolTipIcon.Warning if counts["failed"] else WF.ToolTipIcon.Info
                    self._notify.ShowBalloonTip(5000, "AppHub", msg, icon)
                except Exception:
                    pass
        self._ui(notify)

    def hide_to_tray(self, notify=True):
        if not self._window or not _ensure_winforms():
            return {"ok": False, "error": "generic"}
        self._hidden = True

        def do_hide():
            if self._flyout is not None and self._flyout.Visible:
                self._flyout.Hide()
            native = getattr(self._window, "native", None)
            if native and not native.IsDisposed:
                native.Hide()
            if self._taskbar and native and not native.IsDisposed:
                try:
                    self._taskbar.set(int(native.Handle.ToInt64()), None)
                except Exception:
                    pass
            if notify and self._notify is not None and not self._notified_bg:
                self._notified_bg = True
                try:
                    self._notify.ShowBalloonTip(3500, "AppHub", self._tr("tip_bg"), WF.ToolTipIcon.Info)
                except Exception:
                    pass
            threading.Timer(0.6, core.trim_memory).start()
        self._ui(do_hide)
        return {"ok": True}

    def show_window(self, open_queue=False):
        if not self._window or not _ensure_winforms():
            return {"ok": True}
        self._hidden = False

        def do_show():
            if self._flyout is not None and self._flyout.Visible:
                self._flyout.Hide()
            native = getattr(self._window, "native", None)
            if native and not native.IsDisposed:
                native.Show()
                if native.WindowState == WF.FormWindowState.Minimized:
                    native.WindowState = WF.FormWindowState.Normal
                native.Activate()
                native.TopMost = True
                native.TopMost = False
            self._sync_ui(self._updater.queue_state())
        self._ui(do_show)
        if open_queue:
            try:
                self._window.evaluate_js("window.openQueueModal && window.openQueueModal()")
            except Exception:
                pass
        return {"ok": True}

    def on_closing(self):
        if self._force_quit:
            self.dispose()
            return True
        if self._updater.has_active_queue():
            self.hide_to_tray(notify=True)
            return False
        self.dispose()
        return True

    def quit_app(self):
        self._force_quit = True
        self._updater.cancel_queue()
        self._updater.cancel()
        self.dispose()
        if self._window:
            try:
                self._window.destroy()
            except Exception:
                pass

    def dispose(self):
        with self._lock:
            if self._disposed:
                return
            self._disposed = True

        def cleanup():
            if self._flyout is not None:
                try:
                    self._flyout.Close()
                    self._flyout.Dispose()
                except Exception:
                    pass
                self._flyout = None
            if self._notify is not None:
                try:
                    self._notify.Visible = False
                    self._notify.Dispose()
                except Exception:
                    pass
                self._notify = None
            if self._icon is not None:
                try:
                    self._icon.Dispose()
                except Exception:
                    pass
                self._icon = None
        if self._window and _WF_LOADED and HAS_WINFORMS:
            native = getattr(self._window, "native", None)
            if native and not native.IsDisposed:
                try:
                    if native.InvokeRequired:
                        native.Invoke(System.Action(cleanup))
                    else:
                        cleanup()
                    return
                except Exception:
                    pass
        cleanup()
