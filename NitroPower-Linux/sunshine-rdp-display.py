#!/usr/bin/env python3
"""
Thin Sunshine prep-cmd hook (`do` / `undo`) talking to rdp-smart-display.service.
"""
import os
import socket
import sys

SOCK_PATH = f"/run/user/{os.getuid()}/rdp-smart-display.sock"


def send(cmd: str) -> str:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(8.0)
    try:
        s.connect(SOCK_PATH)
        s.sendall((cmd + "\n").encode("utf-8"))
        return s.recv(512).decode("utf-8", errors="ignore").strip()
    finally:
        s.close()


def main():
    if len(sys.argv) < 2:
        print("Usage: sunshine-rdp-display start | stop [--no-lock] | status")
        sys.exit(1)
    cmd = sys.argv[1]
    if cmd == "start":
        w = int(os.environ.get("SUNSHINE_CLIENT_WIDTH", "2560") or 2560)
        h = int(os.environ.get("SUNSHINE_CLIENT_HEIGHT", "1440") or 1440)
        fps = int(os.environ.get("SUNSHINE_CLIENT_FPS", "120") or 120)
        print(send(f"START {w} {h} {fps}"))
    elif cmd == "stop":
        extra = " --no-lock" if "--no-lock" in sys.argv else ""
        print(send(f"STOP{extra}"))
    elif cmd == "status":
        print(send("STATUS"))
    elif cmd in ("wake", "WAKE_LOCAL"):
        print(send("WAKE_LOCAL"))
    elif cmd in ("remote", "FOCUS_REMOTE"):
        print(send("FOCUS_REMOTE"))
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(2)


if __name__ == "__main__":
    main()
