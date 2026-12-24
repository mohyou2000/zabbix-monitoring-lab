#!/usr/bin/env python3
"""Offline test of scripts/validate_templates.py.

The validator reads template exports, so each case here copies one, breaks one
thing, and checks that the run fails on it. Run from the repo root:

    python3 tests/test_validate_templates.py
"""

import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "scripts", "validate_templates.py")
TEMPLATES = os.path.join(ROOT, "templates")
SOURCE = os.path.join(TEMPLATES, "template_app_noc_trapper_demo.yaml")

failures = []


def check(description, ok):
    print("[{}] {}".format("ok  " if ok else "FAIL", description))
    if not ok:
        failures.append(description)


def run(*argv, cwd=ROOT):
    return subprocess.run([sys.executable, SCRIPT] + list(argv),
                          capture_output=True, text=True, cwd=cwd)


def copy_template(workdir):
    path = os.path.join(workdir, "template.yaml")
    shutil.copy2(SOURCE, path)
    return path


def edit(path, old, new):
    with open(path) as handle:
        text = handle.read()
    if old not in text:
        raise SystemExit("fixture drift: {!r} not in {}".format(old, path))
    with open(path, "w") as handle:
        handle.write(text.replace(old, new, 1))


def main():
    # ---- the repo as it stands ---------------------------------------------
    proc = run()
    check("the repo's templates pass", proc.returncode == 0)
    check("all five files are checked", "across 5 file(s)" in proc.stdout)

    # ---- one untouched copy -------------------------------------------------
    with tempfile.TemporaryDirectory() as workdir:
        path = copy_template(workdir)
        proc = run(path)
        check("an untouched copy passes", proc.returncode == 0)

        # ---- uuid problems --------------------------------------------------
        edit(path, "uuid: ec0b3541b0b84d6598f0928bc45828ea", "uuid: EC0B3541B0B84D6598F0928BC45828EA")
        proc = run(path)
        check("an uppercase uuid fails", proc.returncode == 1)
        shutil.copy2(SOURCE, path)

        edit(path, "uuid: 7a6c5835dd36456d99a959134b0ba56c", "uuid: 01004cd939724f4c88f2083df451a3e0")
        proc = run(path)
        check("a duplicated uuid fails", proc.returncode == 1)
        check("the duplicate is named", "uuid is unique" in proc.stdout)
        shutil.copy2(SOURCE, path)

        edit(path, "    - uuid: 7a6c5835dd36456d99a959134b0ba56c\n", "")
        proc = run(path)
        check("a missing uuid fails", proc.returncode == 1)
        shutil.copy2(SOURCE, path)

        # ---- keys ------------------------------------------------------------
        edit(path, "key: noc.push.process.zombies", "key: noc.push.heartbeat")
        proc = run(path)
        check("a duplicate item key fails", proc.returncode == 1)
        check("the duplicate key is named", "duplicate key" in proc.stdout)
        shutil.copy2(SOURCE, path)

        edit(path, "key: noc.push.process.zombies", "")
        proc = run(path)
        check("an item with no key fails", proc.returncode == 1)
        shutil.copy2(SOURCE, path)

        edit(path, "type: TRAP\n      key: noc.push.process.zombies", "type: TRAPPER\n      key: noc.push.process.zombies")
        proc = run(path)
        check("an unknown item type fails", proc.returncode == 1)
        shutil.copy2(SOURCE, path)

        # ---- preprocessing ---------------------------------------------------
        edit(path, "      value_type: UNSIGNED\n      description: 1 every time",
             "      value_type: UNSIGNED\n      preprocessing:\n      - type: MAGIC_NUMBER\n      description: 1 every time")
        proc = run(path)
        check("an unknown preprocessing type fails", proc.returncode == 1)
        shutil.copy2(SOURCE, path)

        # ---- trigger expressions ---------------------------------------------
        edit(path, "last(/NOC trapper demo/noc.push.load.per.core)",
             "last(/NOC trapper demo/noc.push.load.per.core.typo)")
        proc = run(path)
        check("a trigger on a key that does not exist fails", proc.returncode == 1)
        check("the missing key is named", "references existing key" in proc.stdout)
        shutil.copy2(SOURCE, path)

        # ---- the export header -----------------------------------------------
        edit(path, "zabbix_export:", "zabbix_export_typo:")
        proc = run(path)
        check("a file without zabbix_export fails", proc.returncode == 1)
        shutil.copy2(SOURCE, path)

        edit(path, "  version: '6.0'", "  version: '3.0'")
        proc = run(path)
        check("an unsupported export version fails", proc.returncode == 1)
        shutil.copy2(SOURCE, path)

        with open(os.path.join(workdir, "broken.yaml"), "w") as handle:
            handle.write("zabbix_export: [ this is not yaml\n")
        proc = run(os.path.join(workdir, "broken.yaml"))
        check("a file that is not YAML fails", proc.returncode == 1)

    # ---- no arguments, empty templates directory ----------------------------
    with tempfile.TemporaryDirectory() as workdir:
        os.makedirs(os.path.join(workdir, "templates"))
        proc = run(cwd=workdir)
        check("no files and an empty templates/ exits non-zero", proc.returncode != 0)
        check("the error says why", "empty" in proc.stderr.lower() or "empty" in proc.stdout.lower())

    print()
    if failures:
        print("{} check(s) failed".format(len(failures)))
        sys.exit(1)
    print("All validate_templates checks passed")


if __name__ == "__main__":
    main()
