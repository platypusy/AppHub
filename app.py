# -*- coding: utf-8 -*-
"""AppHub 入口：用 pywebview 承載 web/ 介面，並把 Api 暴露給前端。"""
import os
import subprocess
import webbrowser

import webview

import core
import tray
import updater

APP_VERSION = core.APP_VERSION
WEB_DIR = os.path.join(core.RES_DIR, "web")


class Api:
    def __init__(self, hub):
        self._hub = hub
        self._window = None
        self._updater = updater.Updater(hub)
        self._tray = tray.TrayController(hub, self._updater)

    def bootstrap(self):
        hub = self._hub
        hub.start_scan(force=False)
        return {**hub.snapshot(), "version": APP_VERSION, "data_path": core.DATA_PATH}

    def state(self):
        return self._hub.snapshot()

    def rescan(self):
        return self._hub.start_scan(force=True)

    def check_updates(self, force=True):
        return self._hub.start_check(bool(force))

    def check_self_update(self, force=True):
        return self._hub.check_self_update(bool(force))

    def icons(self, ids):
        wanted = set(ids or [])
        result = {}
        for item in self._hub.view():
            if item["id"] in wanted:
                uri = core.icons.uri(item.get("icon_src"))
                if uri:
                    result[item["id"]] = uri
        return result

    def list_releases(self, item_id):
        return self._updater.listing(item_id)

    def release_assets(self, item_id, tag):
        return self._updater.assets(item_id, tag)

    def start_update(self, item_id, tag, asset):
        return self._updater.start(item_id, tag, asset)

    def cancel_update(self):
        return self._updater.cancel()

    def update_task(self):
        return self._updater.state()

    def run_update(self):
        return self._updater.run()

    def reveal_update(self):
        return self._updater.reveal()

    def queue_state(self):
        return self._updater.queue_state()

    def enqueue_updates(self, specs):
        return self._updater.enqueue(specs or [])

    def cancel_queue(self, item_id=None):
        return self._updater.cancel_queue(item_id)

    def clear_queue(self):
        return self._updater.clear_queue()

    def run_queue_item(self, item_id):
        return self._updater.run_queue_item(item_id)

    def reveal_queue_item(self, item_id):
        return self._updater.reveal_queue_item(item_id)

    def hide_to_tray(self, notify=True):
        return self._tray.hide_to_tray(bool(notify))

    def network_info(self):
        return self._hub.network_info()

    def set_proxy(self, cfg):
        return self._hub.set_proxy(cfg or {})

    def test_proxy(self, cfg):
        return self._hub.test_proxy(cfg or {})

    def download_info(self):
        return self._updater.download_info()

    def pick_download_dir(self):
        picked = self._window.create_file_dialog(webview.FOLDER_DIALOG, directory=self._updater.root())
        return picked[0] if picked else ""

    def set_download_dir(self, path, migrate=True):
        return self._updater.set_root(path or "", bool(migrate))

    def open_download_dir(self):
        return self._updater.open_root()

    def set_github_token(self, token):
        return self._hub.set_token(token)

    def clear_github_token(self):
        return self._hub.clear_token()

    def update_settings(self, fields):
        return self._hub.update_settings(fields or {})

    def reset_settings(self):
        return self._hub.reset_settings()

    def update_item(self, item_id, fields):
        return self._hub.update_item(item_id, fields or {})

    def add_category(self, name, icon=""):
        return self._hub.add_category(name, icon)

    def rename_category(self, old, new, icon=None):
        return self._hub.rename_category(old, new, icon)

    def delete_category(self, name):
        return self._hub.delete_category(name)

    def add_custom(self, form):
        return self._hub.add_custom(form or {})

    def remove_custom(self, item_id):
        return self._hub.remove_custom(item_id)

    def fetch_homepage(self, item_id):
        return self._hub.fetch_homepage(item_id)

    def open_location(self, item_id):
        """在檔案總管顯示位置，不執行該程式。"""
        item = self._hub.get(item_id)
        if not item or not item.get("path"):
            return {"ok": False, "error": "no_path"}
        target = item["exe"] or item["path"]
        try:
            if os.path.isfile(target):
                subprocess.Popen(f'explorer /select,"{os.path.normpath(target)}"')
            elif os.path.isdir(target):
                subprocess.Popen(["explorer", os.path.normpath(target)])
            else:
                return {"ok": False, "error": "path_not_found"}
        except OSError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True}

    def open_url(self, url):
        if not core.is_web_url(url):
            return {"ok": False, "error": "invalid_url"}
        webbrowser.open(url)
        return {"ok": True}

    def copy_text(self, text):
        try:
            subprocess.run(["clip"], input=str(text).encode("utf-16-le"), check=True,
                           creationflags=core.NO_WINDOW)
        except (OSError, subprocess.SubprocessError) as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True}

    def pick_path(self, folder=False):
        kind = webview.FOLDER_DIALOG if folder else webview.OPEN_DIALOG
        picked = self._window.create_file_dialog(kind)
        return picked[0] if picked else ""


def main():
    api = Api(core.Hub())
    window = webview.create_window("AppHub", os.path.join(WEB_DIR, "index.html"), js_api=api,
                                   width=1320, height=840, min_size=(980, 620))
    api._window = window
    api._tray.attach(window)
    webview.start()


if __name__ == "__main__":
    main()
