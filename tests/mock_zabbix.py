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


def record(entry):
    with open(STATE_PATH, "a") as handle:
        handle.write(json.dumps(entry) + "\n")


def handle_method(method, params):
    if method == "apiinfo.version":
        return "6.0.5"
    if method == "hostgroup.get":
        wanted = (params or {}).get("filter", {}).get("name")
        return [g for g in GROUPS if not wanted or g["name"] in wanted]
    if method == "template.get":
        wanted = (params or {}).get("filter", {}).get("name")
        return [t for t in TEMPLATES if not wanted or t["name"] in wanted]
    if method == "host.get":
        wanted = (params or {}).get("filter", {}).get("host")
        return [h for h in HOSTS if not wanted or h["host"] in wanted]
    if method == "host.create":
        hostid = str(NEXT_HOSTID[0])
        NEXT_HOSTID[0] += 1
        HOSTS.append({"hostid": hostid, "host": params["host"], "name": params["host"]})
        record({"method": "host.create", "params": params, "assigned_hostid": hostid})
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
        try:
            result = handle_method(body["method"], body.get("params"))
            reply = {"jsonrpc": "2.0", "result": result, "id": body.get("id")}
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
