#!/usr/bin/env python3
"""Offline test of scripts/haproxy_stats.py.

Runs the collector the way the agent runs it: against a saved "show stat" /
"show info" file, and against a TCP stats socket served by a thread in this
process. No HAProxy needed. Run from the repo root:

    python3 tests/test_haproxy_stats.py
"""

import json
import os
import socket
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "scripts", "haproxy_stats.py")
STAT_CSV = os.path.join(HERE, "fixtures", "haproxy_show_stat.csv")
INFO_TXT = os.path.join(HERE, "fixtures", "haproxy_show_info.txt")

failures = []


def check(description, ok):
    print("[{}] {}".format("ok  " if ok else "FAIL", description))
    if not ok:
        failures.append(description)


def run(*argv):
    return subprocess.run([sys.executable, SCRIPT] + list(argv),
                          capture_output=True, text=True, cwd=ROOT)


def serve_once(payload, ready):
    """One-connection TCP server: read a line, send payload, close."""
    server = socket.socket()
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    ready.append(server.getsockname()[1])

    def loop():
        try:
            connection, _ = server.accept()
            with connection:
                connection.recv(1024)
                connection.sendall(payload.encode("utf-8"))
        finally:
            server.close()

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    return thread


def main():
    # ---- saved file, discovery ---------------------------------------------
    proc = run("--file", STAT_CSV, "discover")
    check("discover against a saved file exits 0", proc.returncode == 0)
    try:
        data = json.loads(proc.stdout)["data"]
    except (ValueError, KeyError):
        data = None
    check("discovery output is a data list", data is not None)
    if data:
        check("every row becomes one discovery entry", len(data) == 6)
        check("a frontend is typed FRONTEND and named by its proxy",
              {"{#PXNAME}": "web", "{#SVNAME}": "FRONTEND",
               "{#TYPE}": "FRONTEND", "{#NAME}": "web"} in data)
        check("a backend is typed BACKEND",
              {"{#PXNAME}": "logs", "{#SVNAME}": "BACKEND",
               "{#TYPE}": "BACKEND", "{#NAME}": "logs"} in data)
        check("a server is typed SERVER and named proxy/server",
              {"{#PXNAME}": "web", "{#SVNAME}": "web01",
               "{#TYPE}": "SERVER", "{#NAME}": "web/web01"} in data)
        check("the four macros are the only keys",
              all(set(entry) == {"{#PXNAME}", "{#SVNAME}", "{#TYPE}", "{#NAME}"}
                  for entry in data))

    # ---- saved file, info ---------------------------------------------------
    proc = run("--file", INFO_TXT, "info")
    check("info against a saved file exits 0", proc.returncode == 0)
    try:
        info = json.loads(proc.stdout)
    except ValueError:
        info = {}
    check("info parses key: value lines", info.get("Name") == "HAProxy")
    check("info keeps values that contain a colon",
          "2.8.5-1ppa1~jammy" in str(info.get("Version")))
    check("info keeps numeric-looking values as text", info.get("Nbthread") == "4")

    # ---- saved file, stats passthrough --------------------------------------
    proc = run("--file", STAT_CSV, "stats")
    check("stats exits 0", proc.returncode == 0)
    with open(STAT_CSV) as handle:
        raw = handle.read()
    check("stats passes the raw text through unchanged", proc.stdout == raw)

    # ---- the socket path ----------------------------------------------------
    with open(STAT_CSV) as handle:
        payload = handle.read()
    ready = []
    thread = serve_once(payload, ready)
    if not ready:
        ready.append(0)
    proc = run("--tcp", "127.0.0.1:{}".format(ready[0]), "discover")
    thread.join(timeout=5)
    check("the TCP stats socket path exits 0", proc.returncode == 0)
    try:
        socket_data = json.loads(proc.stdout)["data"]
    except (ValueError, KeyError):
        socket_data = None
    check("the socket path produces the same discovery as the file",
          socket_data == data)

    # ---- failures -----------------------------------------------------------
    proc = run("discover")
    check("no socket and no file exits non-zero", proc.returncode != 0)
    check("the error says what to pass", "--socket" in proc.stderr)

    proc = run("--file", "/nonexistent/haproxy.csv", "discover")
    check("a missing file exits non-zero", proc.returncode != 0)

    # ---- a file with no header line ----------------------------------------
    import tempfile
    with tempfile.TemporaryDirectory() as workdir:
        headerless = os.path.join(workdir, "headerless.csv")
        with open(headerless, "w") as handle:
            handle.write("web,FRONTEND,,,12,45\n")
        proc = run("--file", headerless, "discover")
        check("a file with no header line exits 0", proc.returncode == 0)
        check("a file with no header line discovers nothing",
              json.loads(proc.stdout)["data"] == [])

    print()
    if failures:
        print("{} check(s) failed".format(len(failures)))
        sys.exit(1)
    print("All haproxy_stats checks passed")


if __name__ == "__main__":
    main()
