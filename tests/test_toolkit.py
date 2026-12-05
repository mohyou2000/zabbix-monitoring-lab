#!/usr/bin/env python3
"""Offline test of zabbix_toolkit.py against the mock Zabbix server.

Starts tests/mock_zabbix.py on a local port, runs the toolkit CLI against
it, and asserts on both the CLI output and the exact JSON-RPC payloads the
mock recorded. Run from the repo root:

    python3 tests/test_toolkit.py
"""

import json
import os
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = "/tmp/zabbix_mock_state.jsonl"
PORT = 18234
BASE = "http://127.0.0.1:{}/api_jsonrpc.php".format(PORT)

failures = []


def check(description, ok):
    print("[{}] {}".format("ok  " if ok else "FAIL", description))
    if not ok:
        failures.append(description)


def run_cli(*argv):
    env = dict(os.environ, ZABBIX_URL=BASE, ZABBIX_TOKEN="test-token")
    proc = subprocess.run(
        [sys.executable, os.path.join(ROOT, "scripts", "zabbix_toolkit.py")] + list(argv),
        capture_output=True, text=True, env=env, cwd=ROOT)
    return proc


def wait_for_server(timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            payload = json.dumps({"jsonrpc": "2.0", "method": "apiinfo.version", "params": [], "id": 1}).encode()
            req = urllib.request.Request(BASE, data=payload, headers={"Content-Type": "application/json-rpc"})
            with urllib.request.urlopen(req, timeout=2) as resp:
                if json.loads(resp.read())["result"] == "6.0.5":
                    return True
        except Exception:
            time.sleep(0.2)
    return False


def main():
    server = subprocess.Popen(
        [sys.executable, os.path.join(ROOT, "tests", "mock_zabbix.py"),
         "--port", str(PORT), "--state", STATE])
    try:
        check("mock server answers apiinfo.version", wait_for_server())

        proc = run_cli("import-hosts", "tests/fixtures/hosts.csv")
        check("import-hosts exits 0", proc.returncode == 0)
        check("import-hosts created 2", "created: 2" in proc.stdout)
        check("import-hosts skipped 1 existing", "skipped (already exist): 1" in proc.stdout
              and "lab-linux-01" in proc.stdout)

        state = [json.loads(line) for line in open(STATE)]
        creates = [s for s in state if s["method"] == "host.create"]
        check("mock recorded 2 host.create calls", len(creates) == 2)
        linux02 = next((c for c in creates if c["params"]["host"] == "lab-linux-02"), None)
        check("lab-linux-02 payload exists", linux02 is not None)
        if linux02:
            check("lab-linux-02 has agent interface 10.0.0.12:10050",
                  linux02["params"]["interfaces"] == [{"type": 1, "main": 1, "useip": 1,
                                                       "ip": "10.0.0.12", "dns": "", "port": "10050"}])
            check("lab-linux-02 group id is 5 (Linux servers)",
                  linux02["params"]["groups"] == [{"groupid": "5"}])
            check("lab-linux-02 template id is 10001",
                  linux02["params"]["templates"] == [{"templateid": "10001"}])

        proc = run_cli("maintenance", "Kernel upgrade", "--hosts", "lab-linux-01", "--duration", "30m")
        check("maintenance exits 0", proc.returncode == 0)
        check("maintenance id 42 returned", "id 42" in proc.stdout)
        state = [json.loads(line) for line in open(STATE)]
        maint = [s for s in state if s["method"] == "maintenance.create"]
        check("maintenance.create recorded", len(maint) == 1)
        if maint:
            check("maintenance covers hostid 10084", maint[0]["params"]["hostids"] == ["10084"])
            check("maintenance period is 1800s", maint[0]["params"]["timeperiods"][0]["period"] == 1800)
            check("maintenance window is 30 minutes",
                  maint[0]["params"]["active_till"] - maint[0]["params"]["active_since"] == 1800)

        proc = run_cli("problem-report")
        check("problem-report exits 0", proc.returncode == 0)
        check("report lists 3 problems", "3 active problem(s)" in proc.stdout)
        check("report names hosts", "lab-linux-01" in proc.stdout and "lab-linux-02" in proc.stdout)
        check("report names problems", "High CPU utilization" in proc.stdout
              and "Zabbix agent is not available" in proc.stdout)
        check("report severity summary", "1 high" in proc.stdout and "1 warning" in proc.stdout
              and "1 average" in proc.stdout)
    finally:
        server.terminate()

    print()
    if failures:
        print("{} check(s) failed".format(len(failures)))
        sys.exit(1)
    print("All toolkit checks passed")


if __name__ == "__main__":
    main()
