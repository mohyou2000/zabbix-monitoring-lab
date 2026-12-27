#!/usr/bin/env python3
"""Offline test of scripts/validate_compose.py.

The point of the loopback rule is that it fails when a port is widened, so most
of these checks feed the validator compose files that are deliberately wrong.
Run from the repo root:

    python3 tests/test_validate_compose.py
"""

import glob
import os
import re
import subprocess
import sys
import tempfile

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "scripts", "validate_compose.py")
COMPOSE = os.path.join(ROOT, "docker-compose.yml")
HA = os.path.join(ROOT, "docker-compose.ha.yml")
DEMO = os.path.join(ROOT, "docker-compose.demo.yml")

failures = []


def check(description, ok):
    print("[{}] {}".format("ok  " if ok else "FAIL", description))
    if not ok:
        failures.append(description)


def run(*argv):
    return subprocess.run([sys.executable, SCRIPT] + list(argv),
                          capture_output=True, text=True, cwd=ROOT)


def variant(workdir, name, source, old, new):
    """Copy a compose file, replacing one line, and return its path."""
    with open(source) as handle:
        text = handle.read()
    if old not in text:
        raise SystemExit("fixture drift: {!r} not in {}".format(old, source))
    path = os.path.join(workdir, name)
    with open(path, "w") as handle:
        handle.write(text.replace(old, new, 1))
    return path


def main():
    # ---- the repo as it stands ---------------------------------------------
    proc = run()
    check("the repo passes with no arguments", proc.returncode == 0)
    compose_files = sorted(glob.glob(os.path.join(ROOT, "docker-compose*.yml")))
    for path in compose_files:
        name = os.path.basename(path)
        check("the run covers {}".format(name),
              "{} parses as YAML".format(name) in proc.stdout)
    # Count the published ports from the files themselves, so a new compose
    # file cannot be added without its ports being checked.
    expected = 0
    for path in compose_files:
        with open(path) as handle:
            services = yaml.safe_load(handle).get("services", {}) or {}
        for svc in services.values():
            expected += len(svc.get("ports", []) or [])
    check("every published port is checked for loopback",
          proc.stdout.count("publishes") == expected)

    proc = run("docker-compose.yml:.env.example")
    check("an explicit compose:env argument still works", proc.returncode == 0)
    check("an explicit run checks only that file",
          "docker-compose.ha.yml parses as YAML" not in proc.stdout)

    with tempfile.TemporaryDirectory() as workdir:
        # ---- a port published on every interface ---------------------------
        widened = variant(workdir, "widened.yml", COMPOSE,
                          'ports: ["127.0.0.1:8080:8080"]', 'ports: ["8080:8080"]')
        proc = run("{}:.env.example".format(widened))
        check("a port with no address fails the run", proc.returncode == 1)
        check("the failure names the port and the address",
              re.search(r"'web' publishes 8080/tcp on 127\.0\.0\.1", proc.stdout) is not None
              and "[FAIL]" in proc.stdout)

        # ---- a port published on a specific non-loopback address -----------
        addressed = variant(workdir, "addressed.yml", COMPOSE,
                            'ports: ["127.0.0.1:8080:8080"]', 'ports: ["0.0.0.0:8080:8080"]')
        proc = run("{}:.env.example".format(addressed))
        check("0.0.0.0 fails the run", proc.returncode == 1)

        # ---- two services on the same host port ----------------------------
        duplicate = variant(workdir, "duplicate.yml", COMPOSE,
                            'ports: ["127.0.0.1:10051:10051"]',
                            'ports: ["127.0.0.1:8080:10051"]')
        proc = run("{}:.env.example".format(duplicate))
        check("a host port used twice fails the run", proc.returncode == 1)
        check("the duplicate is reported with both services",
              "used twice" in proc.stdout)

        # ---- the HA file on its own ----------------------------------------
        ha_widened = variant(workdir, "ha-widened.yml", HA,
                             'ports: ["127.0.0.1:10052:10051"]',
                             'ports: ["10052:10051"]')
        proc = run("{}:.env.ha.example".format(ha_widened))
        check("the HA file is held to the same rule", proc.returncode == 1)

        # ---- a variable with no default that is not documented -------------
        undocumented = variant(workdir, "undocumented.yml", COMPOSE,
                               "      DB_SERVER_HOST: db",
                               "      DB_SERVER_HOST: db\n      EXTRA_VAR: ${SOME_UNDOCUMENTED_VAR}")
        proc = run("{}:.env.example".format(undocumented))
        check("an undocumented variable with no default fails the run",
              proc.returncode == 1 and "SOME_UNDOCUMENTED_VAR" in proc.stdout)

        # ---- a variable with a default needs no documentation --------------
        defaulted = variant(workdir, "defaulted.yml", COMPOSE,
                            "      DB_SERVER_HOST: db",
                            "      DB_SERVER_HOST: db\n      EXTRA_VAR: ${SOME_UNDOCUMENTED_VAR:-x}")
        proc = run("{}:.env.example".format(defaulted))
        check("a variable with a default passes", proc.returncode == 0)

    # ---- the demo file is really covered -----------------------------------
    with open(DEMO) as handle:
        demo_text = handle.read()
    check("the demo file publishes on loopback already",
          '127.0.0.1:8080:8080' in demo_text and '127.0.0.1:3000:3000' in demo_text)

    print()
    if failures:
        print("{} check(s) failed".format(len(failures)))
        sys.exit(1)
    print("All validate_compose checks passed")


if __name__ == "__main__":
    main()
