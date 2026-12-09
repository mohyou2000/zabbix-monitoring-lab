#!/usr/bin/env python3
"""Offline test of scripts/noc_checks.py against a saved /proc tree.

Runs the collector CLI against tests/fixtures/proc_root, where every file the
checks read is a copy with known contents, and asserts the values it prints.
Also covers the failure paths (a source that is missing, an unknown TCP
state), the /proc/stat CPU fallback, and log-age / inode-percent on a temp
directory. Run from the repo root:

    python3 tests/test_noc_checks.py
"""

import json
import os
import subprocess
import sys
import tempfile
import time

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "noc_checks.py")
PROC_ROOT = os.path.join(ROOT, "tests", "fixtures", "proc_root")

failures = []


def check(description, ok):
    print("[{}] {}".format("ok  " if ok else "FAIL", description))
    if not ok:
        failures.append(description)


def run(*argv, root=PROC_ROOT):
    command = [sys.executable, SCRIPT]
    if root:
        command += ["--root", root]
    command += list(argv)
    return subprocess.run(command, capture_output=True, text=True)


def main():
    proc = run("discovery")
    check("discovery exits 0", proc.returncode == 0)
    try:
        states = sorted(item["{#TCP_STATE}"] for item in json.loads(proc.stdout)["data"])
    except (ValueError, KeyError, TypeError):
        states = []
        check("discovery prints LLD JSON", False)
    check("discovery lists the five states present",
          states == ["CLOSE_WAIT", "ESTABLISHED", "LISTEN", "SYN_SENT", "TIME_WAIT"])

    for state, expected in [("ESTABLISHED", "4"), ("TIME_WAIT", "2"), ("LISTEN", "2"),
                            ("CLOSE_WAIT", "1"), ("SYN_SENT", "1"), ("FIN_WAIT1", "0"),
                            ("time_wait", "2")]:
        proc = run("tcp-state", state)
        check("tcp-state {} prints {}".format(state, expected),
              proc.returncode == 0 and proc.stdout.strip() == expected)

    proc = run("tcp-state", "BOGUS")
    check("unknown TCP state exits 1", proc.returncode == 1)
    check("unknown TCP state names the known states", "known states" in proc.stderr)

    proc = run("tcp-state", "TIME;WAIT")
    check("a state name with shell characters exits 1", proc.returncode == 1)

    proc = run("conntrack")
    check("conntrack prints 19.07", proc.returncode == 0 and proc.stdout.strip() == "19.07")
    proc = run("file-nr")
    check("file-nr prints 2.34", proc.returncode == 0 and proc.stdout.strip() == "2.34")
    proc = run("load-per-core")
    check("load-per-core prints 0.43", proc.returncode == 0 and proc.stdout.strip() == "0.43")
    proc = run("zombies")
    check("zombies counts 2, including the one with parentheses in its name",
          proc.returncode == 0 and proc.stdout.strip() == "2")

    # CPU count falls back to /proc/stat when /proc/cpuinfo is not there.
    with tempfile.TemporaryDirectory() as bare:
        os.makedirs(os.path.join(bare, "proc"))
        for name in ("loadavg", "stat"):
            with open(os.path.join(PROC_ROOT, "proc", name)) as source:
                text = source.read()
            with open(os.path.join(bare, "proc", name), "w") as target:
                target.write(text)
        proc = run("load-per-core", root=bare)
        check("load-per-core falls back to /proc/stat for the CPU count",
              proc.returncode == 0 and proc.stdout.strip() == "0.43")

        proc = run("zombies", root=bare)
        check("zombies on a tree with no processes prints 0",
              proc.returncode == 0 and proc.stdout.strip() == "0")

        proc = run("tcp-state", "ESTABLISHED", root=bare)
        check("a missing /proc/net/tcp exits 1", proc.returncode == 1)
        check("a missing /proc/net/tcp says what it could not read",
              "cannot read" in proc.stderr)

        proc = run("all", root=bare)
        check("all still exits 0 when sources are missing", proc.returncode == 0)
        check("all keeps the metrics it could read",
              "noc.load.per.core 0.43" in proc.stdout and "noc.process.zombies 0" in proc.stdout)
        check("all reports what it skipped on stderr",
              "unavailable" in proc.stderr and "noc.files.used.pct" in proc.stderr)

    with tempfile.TemporaryDirectory() as workdir:
        log = os.path.join(workdir, "syslog")
        with open(log, "w") as handle:
            handle.write("Dec  9 09:00:00 lab-linux-01 systemd[1]: started\n")
        hour_ago = time.time() - 3600
        os.utime(log, (hour_ago, hour_ago))
        proc = run("log-age", log)
        age = int(proc.stdout.strip() or -1)
        check("log-age reports about an hour", proc.returncode == 0 and 3595 <= age <= 3605)

        proc = run("log-age", os.path.join(workdir, "does-not-exist"))
        check("log-age on a missing file exits 1", proc.returncode == 1)

        proc = run("inode-percent", workdir)
        value = proc.stdout.strip()
        try:
            number = float(value)
        except ValueError:
            number = -1.0
        check("inode-percent prints a percentage",
              proc.returncode == 0 and 0.0 <= number <= 100.0 and len(value.split(".")[-1]) == 2)

    proc = run("all")
    printed = dict(line.split(" ", 1) for line in proc.stdout.strip().splitlines())
    check("all prints every metric", proc.returncode == 0 and len(printed) == 10)
    check("all uses the keys the template expects",
          set(printed) == {"noc.load.per.core", "noc.process.zombies", "noc.conntrack.used.pct",
                           "noc.files.used.pct", "noc.tcp.established", "noc.tcp.time_wait",
                           "noc.tcp.close_wait", "noc.tcp.listen", "noc.tcp.syn_sent",
                           "noc.tcp.other"})

    proc = run("trapper", "--host", "lab-linux-01")
    lines = proc.stdout.strip().splitlines()
    check("trapper exits 0", proc.returncode == 0)
    check("trapper sends a heartbeat first", lines[:1] == ["lab-linux-01 noc.push.heartbeat 1"])
    check("trapper prints 11 lines for 10 metrics plus the heartbeat", len(lines) == 11)
    check("trapper keys carry the push prefix",
          all(line.startswith("lab-linux-01 noc.push.") for line in lines))
    check("trapper values are the collected ones",
          "lab-linux-01 noc.push.load.per.core 0.43" in lines
          and "lab-linux-01 noc.push.process.zombies 2" in lines)

    # The userparameter file, the template and what the collector pushes have
    # to stay in step, so read all three and compare the keys.
    def base(key):
        return key.split("[")[0]

    with open(os.path.join(ROOT, "scripts", "noc_checks.conf")) as handle:
        conf_keys = {base(line.split("=", 1)[1].split(",", 1)[0])
                     for line in handle if line.startswith("UserParameter=")}

    with open(os.path.join(ROOT, "templates", "template_app_noc_checks_by_agent.yaml")) as handle:
        checks_template = yaml.safe_load(handle)["zabbix_export"]["templates"][0]
    template_keys = {base(item["key"]) for item in checks_template["items"]}
    discovery = checks_template["discovery_rules"][0]
    template_keys.add(discovery["key"])
    template_keys.update(base(proto["key"]) for proto in discovery["item_prototypes"])
    check("the userparameter file and the agent template define the same keys",
          conf_keys == template_keys)

    with open(os.path.join(ROOT, "templates", "template_app_noc_trapper_demo.yaml")) as handle:
        push_template = yaml.safe_load(handle)["zabbix_export"]["templates"][0]
    push_keys = {item["key"] for item in push_template["items"]}
    check("every key the collector pushes has a trapper item in the template",
          {line.split()[1] for line in lines} == push_keys)

    print()
    if failures:
        print("{} check(s) failed".format(len(failures)))
        sys.exit(1)
    print("All noc_checks checks passed")


if __name__ == "__main__":
    main()
