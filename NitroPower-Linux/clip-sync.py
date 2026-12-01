#!/usr/bin/env python3
"""
clip-sync — shared clipboard between this Ubuntu (GNOME Wayland) and the Windows PC over Tailscale.

Ctrl+C on one side, Ctrl+V on the other: text, images and files/folders.

- GNOME Wayland only lets the focused window read the clipboard, so this runs GTK4 on XWayland
  (GDK_BACKEND=x11), which Mutter keeps in sync with the Wayland clipboard (same trick as CopyQ).
- Listens only on the Tailscale IP; the Windows side (clip-sync.ps1) must send the shared token.
- Frame: 4-byte big-endian header length, JSON header, then `size` payload bytes.
  text -> UTF-8, image -> PNG, files -> ZIP (stored) of the copied files/folders.
- Received files land in ~/.cache/clip-sync/recv/<timestamp>/ (cleaned after 3 days) and are
  offered to Nautilus as a normal file copy.
"""
import hashlib
import json
import os
import queue
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import zipfile

os.environ.setdefault("GDK_BACKEND", "x11")

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk  # noqa: E402

PORT = 47901
CONF_DIR = os.path.expanduser("~/.config/clip-sync")
TOKEN_FILE = os.path.join(CONF_DIR, "token")
RECV_DIR = os.path.expanduser("~/.cache/clip-sync/recv")
WIN_TEMPLATE = "/usr/local/share/clip-sync/clip-sync.ps1"
MAX_FILES_BYTES = 2 * 1024 ** 3
KEEP_RECV_DAYS = 3


def log(msg: str):
    sys.stderr.write(f"[{time.strftime('%H:%M:%S')}] {msg}\n")
    sys.stderr.flush()


def load_token() -> str:
    os.makedirs(CONF_DIR, exist_ok=True)
    try:
        tok = open(TOKEN_FILE, encoding="utf-8").read().strip()
        if tok:
            return tok
    except OSError:
        pass
    tok = secrets.token_hex(24)
    fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(tok + "\n")
    return tok


def tailscale_ip() -> str | None:
    try:
        out = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=5).stdout.split()
        return out[0] if out else None
    except Exception:
        return None


def render_windows_script(token: str, ip: str) -> tuple[str, bytes]:
    """Windows script with this machine's token/IP baked in; version = template hash."""
    tpl = open(WIN_TEMPLATE, encoding="ascii").read()
    version = hashlib.sha256(tpl.encode()).hexdigest()[:12]
    code = (tpl.replace("__SERVER_IP__", ip).replace("__PORT__", str(PORT))
            .replace("__TOKEN__", token).replace("__VERSION__", version))
    return version, code.replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii")


def recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(min(1 << 20, n - len(buf)))
        if not chunk:
            raise ConnectionError("peer closed")
        buf += chunk
    return bytes(buf)


def zip_paths(paths: list[str]) -> tuple[str, list[str]]:
    """Zips files/folders (no compression: fast, media is already compressed). Returns (zip path, top names)."""
    total = 0
    for p in paths:
        if os.path.isdir(p):
            for root, _, files in os.walk(p):
                total += sum(os.path.getsize(os.path.join(root, f)) for f in files if os.path.isfile(os.path.join(root, f)))
        elif os.path.isfile(p):
            total += os.path.getsize(p)
    if total > MAX_FILES_BYTES:
        raise ValueError(f"{total / 1024 ** 2:.0f} MB > {MAX_FILES_BYTES // 1024 ** 2} MB limit")
    fd, zpath = tempfile.mkstemp(prefix="clip-sync-", suffix=".zip")
    os.close(fd)
    names = []
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
        for p in paths:
            p = p.rstrip("/")
            base = os.path.basename(p)
            names.append(base)
            if os.path.isdir(p):
                z.write(p, base)
                for root, dirs, files in os.walk(p):
                    for d in dirs:
                        full = os.path.join(root, d)
                        z.write(full, os.path.join(base, os.path.relpath(full, p)))
                    for f in files:
                        full = os.path.join(root, f)
                        z.write(full, os.path.join(base, os.path.relpath(full, p)))
            else:
                z.write(p, base)
    return zpath, names


def safe_extract(zpath: str, dest: str):
    root = os.path.realpath(dest)
    with zipfile.ZipFile(zpath) as z:
        for info in z.infolist():
            target = os.path.realpath(os.path.join(dest, info.filename))
            if target != root and not target.startswith(root + os.sep):
                raise ValueError(f"unsafe path in zip: {info.filename}")
        z.extractall(dest)


def cleanup_recv():
    cutoff = time.time() - KEEP_RECV_DAYS * 86400
    try:
        for d in os.listdir(RECV_DIR):
            full = os.path.join(RECV_DIR, d)
            if os.path.getmtime(full) < cutoff:
                shutil.rmtree(full, ignore_errors=True)
    except OSError:
        pass


class ClipSync:
    def __init__(self):
        Gtk.init()
        self.cb = Gdk.Display.get_default().get_clipboard()
        self.token = load_token()
        self.conn = None
        self.conn_lock = threading.Lock()
        self.outq: queue.Queue = queue.Queue()
        self.provider = None
        self.last_sig = None  # digest of the last content sent or received (GNOME re-announces it)
        self.cb.connect("changed", self.on_local_change)

    def _fresh(self, kind: str, data: bytes) -> bool:
        sig = hashlib.sha256(kind.encode() + b"\0" + data).hexdigest()
        if sig == self.last_sig:
            return False
        self.last_sig = sig
        return True

    # ---------- local clipboard -> PC ----------
    def on_local_change(self, cb):
        if cb.is_local() or self.conn is None:
            return
        formats = cb.get_formats()
        if formats.contain_mime_type("x-special/gnome-copied-files") or formats.contain_mime_type("text/uri-list"):
            mime = "x-special/gnome-copied-files" if formats.contain_mime_type("x-special/gnome-copied-files") else "text/uri-list"
            self._read_bytes(mime, self._send_uris)
        elif formats.contain_gtype(GObject.TYPE_STRING) or formats.contain_mime_type("text/plain"):
            # Text first (spreadsheet cells also carry an image); "copy image" in a browser
            # brings the URL as text, so that case is sent as the image.
            cb.read_text_async(None, self._got_text)
        elif self._has_image(formats):
            cb.read_texture_async(None, self._got_texture)

    @staticmethod
    def _has_image(formats) -> bool:
        return formats.contain_gtype(Gdk.Texture) or any(m.startswith("image/") for m in formats.get_mime_types() or [])

    def _read_bytes(self, mime: str, done):
        def on_read(cb, res):
            try:
                stream, _ = cb.read_finish(res)
            except GLib.Error as e:
                log(f"read {mime} err: {e.message}")
                return
            out = Gio.MemoryOutputStream.new_resizable()

            def on_splice(o, r):
                try:
                    o.splice_finish(r)
                    done(o.steal_as_bytes().get_data())
                except GLib.Error as e:
                    log(f"splice {mime} err: {e.message}")

            out.splice_async(stream, Gio.OutputStreamSpliceFlags.CLOSE_SOURCE | Gio.OutputStreamSpliceFlags.CLOSE_TARGET,
                             GLib.PRIORITY_DEFAULT, None, on_splice)

        self.cb.read_async([mime], GLib.PRIORITY_DEFAULT, None, on_read)

    def _got_text(self, cb, res):
        try:
            text = cb.read_text_finish(res)
        except GLib.Error as e:
            log(f"read text err: {e.message}")
            return
        if text and "\n" not in text.strip() and text.strip().startswith(("http://", "https://")) \
                and self._has_image(cb.get_formats()):
            cb.read_texture_async(None, self._got_texture)
            return
        if text and self._fresh("text", text.replace("\r\n", "\n").encode("utf-8")):
            self.outq.put(({"type": "text"}, text.encode("utf-8")))
            log(f"-> PC: text ({len(text)} chars)")

    def _got_texture(self, cb, res):
        try:
            tex = cb.read_texture_finish(res)
        except GLib.Error as e:
            log(f"read image err: {e.message}")
            return
        if tex:
            png = tex.save_to_png_bytes().get_data()
            if not self._fresh("image", png):
                return
            self.outq.put(({"type": "image"}, png))
            log(f"-> PC: image {tex.get_width()}x{tex.get_height()} ({len(png) // 1024} KB)")

    def _send_uris(self, data: bytes):
        paths = []
        for line in data.decode("utf-8", "ignore").splitlines():
            line = line.strip()
            if line.startswith("file://"):
                paths.append(urllib.parse.unquote(urllib.parse.urlparse(line).path))
        paths = [p for p in paths if os.path.exists(p)]
        if not paths or not self._fresh("files", "\n".join(paths).encode()):
            return

        def work():
            try:
                zpath, names = zip_paths(paths)
            except Exception as e:
                log(f"files not sent: {e}")
                return
            self.outq.put(({"type": "files", "names": names}, zpath))
            log(f"-> PC: files {names}")

        threading.Thread(target=work, daemon=True).start()

    # ---------- PC -> local clipboard ----------
    def _set(self, providers):
        self.provider = Gdk.ContentProvider.new_union(providers)
        self.cb.set_content(self.provider)
        return False

    def set_text(self, text: str):
        raw = text.replace("\r\n", "\n").encode("utf-8")
        self._fresh("text", raw)
        data = GLib.Bytes.new(raw)
        self._set([Gdk.ContentProvider.new_for_bytes("text/plain;charset=utf-8", data),
                   Gdk.ContentProvider.new_for_bytes("text/plain", data)])

    def set_image(self, png: bytes):
        self._fresh("image", png)
        self._set([Gdk.ContentProvider.new_for_bytes("image/png", GLib.Bytes.new(png))])

    def set_files(self, paths: list[str]):
        self._fresh("files", "\n".join(paths).encode())
        uris = [GLib.filename_to_uri(p, None) for p in paths]
        self._set([
            Gdk.ContentProvider.new_for_bytes("x-special/gnome-copied-files", GLib.Bytes.new(("copy\n" + "\n".join(uris)).encode())),
            Gdk.ContentProvider.new_for_bytes("text/uri-list", GLib.Bytes.new(("\r\n".join(uris) + "\r\n").encode())),
            Gdk.ContentProvider.new_for_bytes("text/plain;charset=utf-8", GLib.Bytes.new("\n".join(paths).encode())),
        ])

    # ---------- network ----------
    def sender(self):
        while True:
            header, payload = self.outq.get()
            with self.conn_lock:
                conn = self.conn
            if conn is None:
                if isinstance(payload, str):
                    os.unlink(payload)
                continue
            try:
                size = os.path.getsize(payload) if isinstance(payload, str) else len(payload)
                hdr = json.dumps(dict(header, size=size)).encode()
                conn.sendall(struct.pack(">I", len(hdr)) + hdr)
                if isinstance(payload, str):
                    with open(payload, "rb") as f:
                        while chunk := f.read(1 << 20):
                            conn.sendall(chunk)
                else:
                    conn.sendall(payload)
            except OSError as e:
                log(f"send err: {e}")
            finally:
                if isinstance(payload, str):
                    os.unlink(payload)

    def handle_client(self, conn: socket.socket, addr):
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        try:
            conn.settimeout(10)
            hlen = struct.unpack(">I", recv_exact(conn, 4))[0]
            if hlen > 4096:
                raise ValueError("bad hello")
            hello = json.loads(recv_exact(conn, hlen))
            if hello.get("type") != "hello" or not secrets.compare_digest(str(hello.get("token", "")), self.token):
                log(f"rejected {addr[0]} (bad token)")
                return
            if not hello.get("version"):
                # pre-update script (e.g. a copy left running as Administrator): it can't be updated
                # or stopped from here, so never let it take over the PC connection
                log(f"rejected {addr[0]}: Windows script without version (old copy still running)")
                return
            conn.settimeout(None)
            with self.conn_lock:
                old, self.conn = self.conn, conn
            if old is not None:
                # shutdown (not close) so the old handler's blocked recv wakes up and the PC sees FIN
                try:
                    old.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            log(f"PC connected: {addr[0]} ({hello.get('host', '?')}, script {hello.get('version', 'antigo')})")
            try:
                version, code = render_windows_script(self.token, conn.getsockname()[0])
                if hello.get("version") != version:
                    log(f"pushing Windows script update -> {version}")
                    self.outq.put(({"type": "update", "version": version}, code))
            except OSError as e:
                log(f"no Windows template to push: {e}")
            while True:
                hlen = struct.unpack(">I", recv_exact(conn, 4))[0]
                if hlen > 1 << 20:
                    raise ValueError("header too big")
                header = json.loads(recv_exact(conn, hlen))
                size = int(header.get("size", 0))
                kind = header.get("type")
                if kind == "ping":
                    continue
                if kind == "log":
                    log(f"PC log: {header.get('msg', '')}")
                    continue
                if kind == "files":
                    if size > MAX_FILES_BYTES:
                        raise ValueError("files too big")
                    self._recv_files(conn, header, size)
                    continue
                payload = recv_exact(conn, size)
                if kind == "text":
                    text = payload.decode("utf-8", "replace")
                    GLib.idle_add(self.set_text, text)
                    log(f"<- PC: text ({len(text)} chars)")
                elif kind == "image":
                    GLib.idle_add(self.set_image, payload)
                    log(f"<- PC: image ({len(payload) // 1024} KB)")
        except (OSError, ValueError, ConnectionError, json.JSONDecodeError) as e:
            log(f"PC {addr[0]} disconnected: {e}")
        finally:
            with self.conn_lock:
                if self.conn is conn:
                    self.conn = None
            conn.close()

    def _recv_files(self, conn: socket.socket, header: dict, size: int):
        os.makedirs(RECV_DIR, exist_ok=True)
        cleanup_recv()
        fd, zpath = tempfile.mkstemp(prefix="clip-sync-in-", suffix=".zip")
        try:
            with os.fdopen(fd, "wb") as f:
                left = size
                while left:
                    chunk = conn.recv(min(1 << 20, left))
                    if not chunk:
                        raise ConnectionError("peer closed mid-file")
                    f.write(chunk)
                    left -= len(chunk)
            dest = os.path.join(RECV_DIR, time.strftime("%Y%m%d-%H%M%S"))
            os.makedirs(dest, exist_ok=True)
            safe_extract(zpath, dest)
            names = [n for n in header.get("names", []) if n and "/" not in n and n not in (".", "..")]
            paths = [os.path.join(dest, n) for n in names if os.path.exists(os.path.join(dest, n))]
            if paths:
                GLib.idle_add(self.set_files, paths)
                log(f"<- PC: files {names} -> {dest}")
        finally:
            os.unlink(zpath)

    def server(self):
        while True:
            ip = tailscale_ip()
            if not ip:
                time.sleep(5)
                continue
            try:
                srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                srv.bind((ip, PORT))
                srv.listen(4)
                log(f"listening on {ip}:{PORT}")
                while True:
                    conn, addr = srv.accept()
                    threading.Thread(target=self.handle_client, args=(conn, addr), daemon=True).start()
            except OSError as e:
                log(f"server err: {e}; retrying")
                time.sleep(5)

    def run(self):
        threading.Thread(target=self.server, daemon=True).start()
        threading.Thread(target=self.sender, daemon=True).start()
        GLib.MainLoop().run()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--token":
        print(load_token())
        sys.exit(0)
    ClipSync().run()
