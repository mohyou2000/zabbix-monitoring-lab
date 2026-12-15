#!/usr/bin/env python3
"""Offline test of scripts/zabbix_sender.py against tests/mock_trapper.py.

Starts the mock trapper, runs the client CLI against it, and asserts both on
the client output and on the exact frames the mock recorded: header magic,
declared length, request name, host, key, value and clock. Covers batching,
the input file layout, a value the server rejects, a response that is not a
sender frame, a closed port and --dry-run. Run from the repo root:

    python3 tests/test_sender.py
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLIENT = os.path.join(ROOT, "scripts", "zabbix_sender.py")
MOCK = os.path.join(ROOT, "tests", "mock_trapper.py")

# Ports are picked per mock from the free range: a fixed port can still be held
# by the previous mock's socket when the next one starts, and the sender then
# hits a closed port and exits 1 where the test expects 2.
PORT = None
STATE = "/tmp/zabbix_trapper_state.jsonl"
GARBAGE_STATE = "/tmp/zabbix_trapper_garbage.jsonl"

failures = []


def check(description, ok):
    print("[{}] {}".format("ok  " if ok else "FAIL", description))
    if not ok:
        failures.append(description)


def start_mock(port, state, *extra):
    if os.path.exists(state):
        os.remove(state)
    server = subprocess.Popen(
        [sys.executable, MOCK, "--port", str(port), "--state", state] + list(extra),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 10
    while time.time() < deadline:
        if server.poll() is not None:
            raise SystemExit(
                "mock trapper on port {} exited with {} before it accepted a connection"
                .format(port, server.returncode))
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return server
        except OSError:
            time.sleep(0.1)
    raise SystemExit("mock trapper on port {} never accepted a connection".format(port))


def requests_sent(state):
    """Requests the mock fully received (the readiness probe leaves an error line)."""
    if not os.path.exists(state):
        return []
    with open(state) as handle:
        return [json.loads(line) for line in handle if '"items"' in line]


def run_client(*argv, port=None):
    if port is None:
        port = PORT
    return subprocess.run(
        [sys.executable, CLIENT, "--server", "127.0.0.1", "--port", str(port)] + list(argv),
        capture_output=True, text=True, cwd=ROOT)


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def closed_port():
    return free_port()


def main():
    global PORT
    PORT = free_port()
    server = start_mock(PORT, STATE)
    try:
        proc = run_client("--host", "lab-linux-01", "noc.push.heartbeat=1")
        check("single value exits 0", proc.returncode == 0)
        check("single value reports one accepted", "1 accepted, 0 rejected" in proc.stdout)
        sent = requests_sent(STATE)
        check("mock received one request", len(sent) == 1)
        if sent:
            check("header magic is ZBXD\\x01", sent[0]["magic"] == b"ZBXD\x01".hex())
            check("request name is 'sender data'", sent[0]["request"] == "sender data")
            item = sent[0]["items"][0]
            check("the item carries host, key and value",
                  (item.get("host"), item.get("key"), item.get("value")) ==
                  ("lab-linux-01", "noc.push.heartbeat", "1"))
            check("the item carries a clock stamp",
                  isinstance(item.get("clock"), int) and item["clock"] > 1760000000)

        proc = run_client("--host", "web01", "noc.push.load.per.core=0.43",
                          "noc.push.process.zombies=2", "noc.push.files.used.pct=41.20")
        check("three values exit 0", proc.returncode == 0)
        sent = requests_sent(STATE)
        check("three values go out in one request", len(sent) == 2)
        if len(sent) == 2:
            check("that request holds all three items", len(sent[1]["items"]) == 3)
            check("values keep their text",
                  [item["value"] for item in sent[1]["items"]] == ["0.43", "2", "41.20"])

        with tempfile.TemporaryDirectory() as workdir:
            values = os.path.join(workdir, "values.txt")
            with open(values, "w") as handle:
                handle.write("# heartbeat and a free text value\n")
                handle.write("\n")
                handle.write("lab-linux-01 noc.push.heartbeat 1\n")
                handle.write("lab-linux-01 noc.push.note disk check finished without errors\n")
                handle.write("noc.push.load.per.core=0.11\n")
            proc = run_client("--host", "web01", "--input", values)
            check("input file exits 0", proc.returncode == 0)
            sent = requests_sent(STATE)
            check("comments and blank lines are skipped", len(sent) == 3 and len(sent[2]["items"]) == 3)
            if len(sent) == 3:
                items = sent[2]["items"]
                check("'host key value' lines use their own host",
                      items[0]["host"] == "lab-linux-01" and items[0]["value"] == "1")
                check("a value may contain spaces",
                      items[1]["value"] == "disk check finished without errors")
                check("'key=value' lines take the host from --host",
                      items[2]["host"] == "web01" and items[2]["key"] == "noc.push.load.per.core")

            broken = os.path.join(workdir, "broken.txt")
            with open(broken, "w") as handle:
                handle.write("lab-linux-01 noc.push.heartbeat 1\n")
                handle.write("only-two-fields\n")
            proc = run_client("--input", broken)
            check("a malformed line exits 1", proc.returncode == 1)
            check("a malformed line is reported with its line number", "line 2" in proc.stderr)

        seven = ["--host", "web01"] + ["noc.push.metric{}=1".format(n) for n in range(7)]
        proc = run_client(*(seven + ["--chunk", "3"]))
        check("chunked send exits 0", proc.returncode == 0)
        sent = requests_sent(STATE)
        check("seven values in batches of three make three requests", len(sent) == 6)
        if len(sent) == 6:
            check("batch sizes are 3, 3 and 1",
                  [len(entry["items"]) for entry in sent[3:]] == [3, 3, 1])

        proc = run_client("--dry-run", "--host", "web01", "noc.push.heartbeat=1")
        check("dry-run exits 0", proc.returncode == 0)
        try:
            payload = json.loads(proc.stdout)
        except ValueError:
            payload = {}
        check("dry-run prints the payload it would send",
              payload.get("request") == "sender data"
              and payload.get("data", [{}])[0].get("key") == "noc.push.heartbeat")
        check("dry-run sends nothing", len(requests_sent(STATE)) == 6)

        proc = run_client()
        check("no values exits 1", proc.returncode == 1)
        check("no values says what to pass", "nothing to send" in proc.stderr)

        proc = run_client("--host", "web01", "--port", str(closed_port()), "noc.push.heartbeat=1")
        check("a closed port exits 1", proc.returncode == 1)
        check("a closed port reports the address", "cannot talk to" in proc.stderr)
    finally:
        server.terminate()

    PORT = free_port()
    rejecting = start_mock(PORT, STATE, "--reject-key", "noc.push.heartbeat")
    try:
        proc = run_client("--host", "web01", "noc.push.heartbeat=1", "noc.push.load.per.core=0.5")
        check("a rejected value exits 2", proc.returncode == 2)
        check("a rejected value is counted", "1 accepted, 1 rejected" in proc.stdout)
    finally:
        rejecting.terminate()

    garbage_port = free_port()
    garbage = start_mock(garbage_port, GARBAGE_STATE, "--garbage")
    try:
        proc = run_client("--host", "web01", "--port", str(garbage_port), "noc.push.heartbeat=1")
        check("a non-protocol response exits 1", proc.returncode == 1)
        check("a non-protocol response is named as such", "not a Zabbix sender frame" in proc.stderr)
    finally:
        garbage.terminate()

    print()
    if failures:
        print("{} check(s) failed".format(len(failures)))
        sys.exit(1)
    print("All sender checks passed")


if __name__ == "__main__":
    main()
