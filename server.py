#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""水印工具本地服务：只监听 127.0.0.1，负责读照片、写成品。"""

import http.server
import json
import shutil
import os
import socket
import subprocess
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_IN = os.path.expanduser(os.environ.get("WM_IN") or "~/Desktop/水印相机/原")
DEFAULT_OUT = os.path.expanduser(os.environ.get("WM_OUT") or "~/Desktop/水印相机/水印")
DEFAULT_DONE = os.path.expanduser(os.environ.get("WM_DONE") or "~/Desktop/水印相机/已用")
IMG_EXT = (".jpg", ".jpeg", ".png", ".webp")
PREFS_FILE = os.path.join(HERE, "设置.json")


def norm_dir(p):
    if not p:
        return ""
    p = os.path.expanduser(p.strip())
    return os.path.abspath(p)


def is_image(name):
    return name.lower().endswith(IMG_EXT) and not name.startswith(".")


def load_prefs():
    try:
        with open(PREFS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_prefs(data):
    try:
        with open(PREFS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def pick_files(start):
    """多选照片（可按住 Command 选多张），返回绝对路径列表"""
    if not start or not os.path.isdir(start):
        start = os.path.expanduser("~/Desktop")
    start = start.replace('"', '')
    body = (
        'set fs to choose file with prompt "选择照片（按住 Command 可以多选）" '
        'default location (POSIX file "%s") with multiple selections allowed\n'
        'set out to ""\n'
        'repeat with f in fs\n'
        '  set out to out & POSIX path of f & linefeed\n'
        'end repeat\n'
        'return out\n'
    ) % start
    script = 'activate\ntry\n' + body + 'on error number -128\n  return ""\nend try'
    try:
        out = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=300)
        lines = [x.strip() for x in (out.stdout or "").splitlines() if x.strip()]
        return lines
    except Exception:
        return []


def pick_folder(start, kind="dir"):
    """用 macOS 原生对话框选文件夹；kind=file 时选一张照片，返回它所在的文件夹"""
    if not start or not os.path.isdir(start):
        start = os.path.expanduser("~/Desktop")
    start = start.replace('"', '')
    if kind == "file":
        body = (
            'set f to choose file with prompt "选一张照片，就用它所在的文件夹" default location (POSIX file "%s")\n'
            'set p to POSIX path of f\n'
            'return do shell script "dirname " & quoted form of p\n'
        ) % start
    else:
        body = (
            'set f to choose folder with prompt "选择文件夹（进入后按右下角「选择」）" default location (POSIX file "%s")\n'
            'return POSIX path of f\n'
        ) % start
    script = 'activate\ntry\n' + body + 'on error number -128\n  return ""\nend try'
    body = None
    try:
        out = subprocess.run(["osascript", "-e", script],
                             capture_output=True, text=True, timeout=180)
        path = (out.stdout or "").strip()
        if path.endswith("/") and len(path) > 1:
            path = path.rstrip("/")
        return path
    except Exception:
        return ""


class Handler(http.server.SimpleHTTPRequestHandler):
    server_version = "WatermarkTool/2.0"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=HERE, **kwargs)

    def log_message(self, fmt, *args):
        pass

    def end_headers(self):
        # 页面改动后刷新就能看到，不用清缓存
        if self.path.endswith(".html") or self.path.endswith("/"):
            self.send_header("Cache-Control", "no-store, must-revalidate")
        super().end_headers()

    def _send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _query(self):
        u = urllib.parse.urlparse(self.path)
        return u.path, urllib.parse.parse_qs(u.query)

    def do_GET(self):
        path, q = self._query()

        if path == "/api/config":
            prefs = load_prefs()
            d_in = norm_dir(prefs.get("in") or DEFAULT_IN)
            d_out = norm_dir(prefs.get("out") or DEFAULT_OUT)
            d_done = norm_dir(prefs.get("done") or DEFAULT_DONE)
            self._send_json({
                "in": d_in,
                "out": d_out,
                "done": d_done,
                "blur": prefs.get("blur"),
                "inExists": os.path.isdir(d_in),
                "outExists": os.path.isdir(d_out),
            })
            return

        if path == "/api/pick":
            start = norm_dir((q.get("start") or [""])[0])
            kind = (q.get("kind") or ["dir"])[0]
            if kind == "files":
                files = pick_files(start)
                self._send_json({"ok": bool(files), "paths": files})
                return
            chosen = pick_folder(start, kind)
            self._send_json({"ok": bool(chosen), "path": chosen})
            return

        if path == "/file":
            full = os.path.abspath(os.path.expanduser((q.get("path") or [""])[0]))
            name = os.path.basename(full)
            if not (os.path.isfile(full) and is_image(name)):
                self.send_error(404)
                return
            try:
                with open(full, "rb") as f:
                    data = f.read()
            except OSError:
                self.send_error(500)
                return
            ext = os.path.splitext(name)[1].lower()
            ctype = {".png": "image/png", ".webp": "image/webp"}.get(ext, "image/jpeg")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "max-age=3600")
            self.end_headers()
            self.wfile.write(data)
            return

        if path == "/api/scan":
            d = norm_dir((q.get("dir") or [""])[0])
            if not d or not os.path.isdir(d):
                self._send_json({"ok": False, "error": "文件夹不存在", "files": []})
                return
            try:
                names = [n for n in os.listdir(d)
                         if is_image(n) and os.path.isfile(os.path.join(d, n))]
            except OSError as e:
                self._send_json({"ok": False, "error": str(e), "files": []})
                return
            names.sort(key=lambda s: s.lower())
            self._send_json({"ok": True, "dir": d, "files": names, "count": len(names)})
            return

        if path == "/img":
            d = norm_dir((q.get("dir") or [""])[0])
            name = os.path.basename((q.get("name") or [""])[0])
            full = os.path.join(d, name)
            if not (os.path.isfile(full) and is_image(name)):
                self.send_error(404)
                return
            try:
                with open(full, "rb") as f:
                    data = f.read()
            except OSError:
                self.send_error(500)
                return
            ext = os.path.splitext(name)[1].lower()
            ctype = {".png": "image/png", ".webp": "image/webp"}.get(ext, "image/jpeg")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "max-age=3600")
            self.end_headers()
            self.wfile.write(data)
            return

        if path == "/api/reveal":
            d = norm_dir((q.get("dir") or [""])[0])
            if os.path.isdir(d):
                subprocess.Popen(["open", d])
                self._send_json({"ok": True})
            else:
                self._send_json({"ok": False, "error": "文件夹不存在"})
            return

        super().do_GET()

    def do_POST(self):
        path, q = self._query()

        if path == "/api/prefs":
            length = int(self.headers.get("Content-Length") or 0)
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            except Exception:
                self._send_json({"ok": False, "error": "参数错误"}, 400)
                return
            prefs = load_prefs()
            for k in ("in", "out", "done"):
                if isinstance(payload.get(k), str) and payload.get(k):
                    prefs[k] = norm_dir(payload[k])
            if isinstance(payload.get("blur"), (int, float)):
                prefs["blur"] = float(payload["blur"])
            ok = save_prefs(prefs)
            self._send_json({"ok": ok})
            return

        if path == "/api/move":
            length = int(self.headers.get("Content-Length") or 0)
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            except Exception:
                self._send_json({"ok": False, "error": "参数错误"}, 400)
                return
            src = norm_dir(payload.get("src") or "")
            dst = norm_dir(payload.get("dst") or "")
            names = payload.get("names") or payload.get("paths") or []
            if not dst or not isinstance(names, list):
                self._send_json({"ok": False, "error": "参数不全"}, 400)
                return
            moved, failed = [], []
            try:
                os.makedirs(dst, exist_ok=True)
            except OSError as e:
                self._send_json({"ok": False, "error": str(e)}, 500)
                return
            for n in names:
                raw = str(n)
                base = os.path.basename(raw)
                if not is_image(base):
                    continue
                s_path = os.path.abspath(os.path.expanduser(raw)) if os.path.isabs(raw) else os.path.join(src, base)
                if not os.path.isfile(s_path):
                    failed.append(base)
                    continue
                target = os.path.join(dst, base)
                stem, ext = os.path.splitext(base)
                i = 2
                while os.path.exists(target):
                    target = os.path.join(dst, "%s (%d)%s" % (stem, i, ext))
                    i += 1
                try:
                    shutil.move(s_path, target)
                    moved.append(base)
                except OSError:
                    failed.append(base)
            self._send_json({"ok": True, "moved": len(moved), "failed": failed})
            return

        if path == "/api/save":
            d = norm_dir((q.get("dir") or [""])[0])
            name = os.path.basename((q.get("name") or [""])[0])
            if not d or not name:
                self._send_json({"ok": False, "error": "参数不全"}, 400)
                return
            length = int(self.headers.get("Content-Length") or 0)
            data = self.rfile.read(length)
            try:
                os.makedirs(d, exist_ok=True)
                with open(os.path.join(d, name), "wb") as f:
                    f.write(data)
            except OSError as e:
                self._send_json({"ok": False, "error": str(e)}, 500)
                return
            self._send_json({"ok": True, "file": name, "bytes": len(data)})
            return

        self.send_error(404)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8777
    while True:
        try:
            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
            break
        except OSError:
            port += 1
            if port > 8787:
                httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
                port = httpd.server_address[1]
                break
    url = "http://127.0.0.1:%d/index.html" % port
    print("")
    print("  水印工具已启动：%s" % url)
    print("  照片只在本机处理，不会上传。")
    print("  用完关闭这个终端窗口即可。")
    print("")
    try:
        subprocess.Popen(["open", url])
    except Exception:
        pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
