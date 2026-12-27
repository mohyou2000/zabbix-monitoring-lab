#!/usr/bin/env python3
"""Tiny mock Zabbix JSON-RPC server for offline testing of the toolkit.

Answers apiinfo.version, hostgroup.get, template.get, host.get, host.create,
maintenance.create and problem.get with canned lab data. Every mutating call
(host.create, maintenance.create) is appended to a state file so tests can
assert exactly what the toolkit sent.

    python3 tests/mock_zabbix.py --port 18080 --state /tmp/mock_state.jsonl

Lab / learning project.
"""

import argparse
import json
import os
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GROUPS = [
    {"groupid": "5", "name": "Linux servers"},
    {"groupid": "6", "name": "Lab"},
]
TEMPLATES = [
    {"templateid": "10001", "host": "Linux by Zabbix agent", "name": "Linux by Zabbix agent"},
]
HOSTS = [
    {"hostid": "10084", "host": "lab-linux-01", "name": "lab-linux-01"},
]
NOW = int(time.time())
PROBLEMS = [
    {"eventid": "901", "name": "High CPU utilization", "severity": "4",
     "clock": str(NOW - 3600), "hosts": [{"hostid": "10084", "name": "lab-linux-01"}]},
    {"eventid": "902", "name": "Disk space is low", "severity": "2",
     "clock": str(NOW - 7200), "hosts": [{"hostid": "10085", "name": "lab-linux-02"}]},
    {"eventid": "903", "name": "Zabbix agent is not available", "severity": "3",
     "clock": str(NOW - 300), "hosts": [{"hostid": "10085", "name": "lab-linux-02"}]},
]

STATE_PATH = None
NEXT_HOSTID = [10090]


class RpcError(Exception):
    """An answer the API would give as a JSON-RPC error, not a result."""

    def __init__(self, message, code=-32602):
        super().__init__(message)
        self.code = code


def record(entry):
    with open(STATE_PATH, "a") as handle:
        handle.write(json.dumps(entry) + "\n")


AUTH_HEADER = [None]


def handle_method(method, params):
    if method == "apiinfo.version":
        # MOCK_API_VERSION lets a test pretend to be the server a run is aimed at.
        return os.environ.get("MOCK_API_VERSION", "6.0.5")
    if method == "hostgroup.get":
        wanted = (params or {}).get("filter", {}).get("name")
        return [g for g in GROUPS if not wanted or g["name"] in wanted]
    if method == "template.get":
        filters = (params or {}).get("filter", {}) or {}
        wanted = filters.get("name") or filters.get("host")
        key = "name" if filters.get("name") else "host"
        return [t for t in TEMPLATES if not wanted or t[key] in wanted]
    if method == "host.get":
        wanted = (params or {}).get("filter", {}).get("host")
        return [h for h in HOSTS if not wanted or h["host"] in wanted]
    if method == "user.login":
        record({"method": "user.login", "params": params, "authorization": AUTH_HEADER[0]})
        return "mock-session-token"
    if method == "configuration.import":
        record({"method": "configuration.import", "params": params,
                "authorization": AUTH_HEADER[0]})
        # MOCK_IMPORT_FAILS makes the import answer the way a server does when it
        # cannot read the export, so the seed's failure path can be driven offline.
        if os.environ.get("MOCK_IMPORT_FAILS"):
            raise RpcError("Invalid params. Unsupported export version 6.0.")
        # The imported templates become visible to template.get, like a real server.
        imported = []
        for name in re.findall(r"^\s*template:\s*(\S.*?)\s*$", params.get("source", ""),
                               re.MULTILINE):
            name = name.strip("'\"")
            if not any(item["host"] == name for item in TEMPLATES):
                TEMPLATES.append({"templateid": str(90000 + len(TEMPLATES)), "host": name,
                                  "name": name})
            imported.append({"name": name})
        return {"templates": {"created": imported, "updated": []}}
    if method == "host.create":
        hostid = str(NEXT_HOSTID[0])
        NEXT_HOSTID[0] += 1
        HOSTS.append({"hostid": hostid, "host": params["host"], "name": params["host"]})
        record({"method": "host.create", "params": params, "assigned_hostid": hostid,
                "authorization": AUTH_HEADER[0]})
        return {"hostids": [hostid]}
    if method == "maintenance.create":
        record({"method": "maintenance.create", "params": params})
        return {"maintenanceids": ["42"]}
    if method == "problem.get":
        return PROBLEMS
    raise ValueError("unsupported method: " + method)


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        AUTH_HEADER[0] = self.headers.get("Authorization")
        try:
            result = handle_method(body["method"], body.get("params"))
            reply = {"jsonrpc": "2.0", "result": result, "id": body.get("id")}
        except RpcError as exc:
            reply = {"jsonrpc": "2.0", "error": {"code": exc.code, "message": str(exc)},
                     "id": body.get("id")}
        except ValueError as exc:
            reply = {"jsonrpc": "2.0", "error": {"code": -32601, "message": str(exc)}, "id": body.get("id")}
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def main():
    global STATE_PATH
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18080)
    parser.add_argument("--state", required=True)
    args = parser.parse_args()
    STATE_PATH = args.state
    open(STATE_PATH, "w").close()
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
