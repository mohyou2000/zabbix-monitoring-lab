#!/usr/bin/env python3
"""Seed the demo stack: templates, host, and real values flowing into Zabbix.

Runs once after the stack is up (the `seed` service in docker-compose.demo.yml
does this automatically). Steps:

1. wait for the Zabbix API to answer
2. log in and import the two templates from templates/ (create or update)
3. create the agent host, linked to both templates
4. push the collector's trapper values to the server with the repo's sender

The pushed load value is set above the template's threshold on purpose, so the
demo has one open problem to look at instead of an empty screen. Everything
else is what noc_checks.py reads from the container it runs in.

Configuration (environment):
    ZABBIX_URL       default http://web:8080/api_jsonrpc.php
    ZABBIX_USER      default Admin
    ZABBIX_PASSWORD  default zabbix
    AGENT_HOST       default lab-agent-01, must match the agent's ZBX_HOSTNAME
    TRAPPER_SERVER   default server
    TRAPPER_PORT     default 10051
    REPO_ROOT        default the parent of this file's directory
    DEMO_LOAD_VALUE  default 5.00, the value pushed for noc.push.load.per.core
    API_TIMEOUT      default 180 seconds to wait for the API

    seed.py --dry-run   print the calls it would make, change nothing

Lab / learning project. Standard library only.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_REPO_ROOT = os.path.dirname(os.path.dirname(HERE))

TEMPLATES = [
    "templates/template_app_noc_checks_by_agent.yaml",
    "templates/template_app_noc_trapper_demo.yaml",
]
IMPORT_RULES = {
    "templates": {"createMissing": True, "updateExisting": True},
    "items": {"createMissing": True, "updateExisting": True},
    "triggers": {"createMissing": True, "updateExisting": True},
    "template_groups": {"createMissing": True},
    "discoveryRules": {"createMissing": True, "updateExisting": True},
    "valueMaps": {"createMissing": True},
}


class SeedError(Exception):
    """A step of the seed could not be completed."""


def settings():
    return {
        "url": os.environ.get("ZABBIX_URL", "http://web:8080/api_jsonrpc.php"),
        "user": os.environ.get("ZABBIX_USER", "Admin"),
        "password": os.environ.get("ZABBIX_PASSWORD", "zabbix"),
        "agent_host": os.environ.get("AGENT_HOST", "lab-agent-01"),
        "trapper_server": os.environ.get("TRAPPER_SERVER", "server"),
        "trapper_port": os.environ.get("TRAPPER_PORT", "10051"),
        "repo_root": os.environ.get("REPO_ROOT", DEFAULT_REPO_ROOT),
        "load_value": os.environ.get("DEMO_LOAD_VALUE", "5.00"),
        "api_timeout": float(os.environ.get("API_TIMEOUT", "180")),
    }


def rpc(config, method, params, token=None, timeout=20):
    payload = {"jsonrpc": "2.0", "method": method, "params": params, "id": 1}
    headers = {"Content-Type": "application/json-rpc"}
    if token:
        # Zabbix 6.4 deprecated the `auth` field and 7.0 expects the header.
        headers["Authorization"] = "Bearer {}".format(token)
    request = urllib.request.Request(config["url"], data=json.dumps(payload).encode(),
                                     headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode())
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise SeedError("{} failed: {}".format(method, exc))
    if "error" in body:
        error = body["error"]
        detail = error.get("data") or ""
        if detail:
            raise SeedError("{} returned {}: {}".format(method, error.get("message"), detail))
        raise SeedError("{} returned {}".format(method, error.get("message")))
    return body["result"]


def wait_for_api(config, dry_run):
    if dry_run:
        print("would wait for {} to answer apiinfo.version".format(config["url"]))
        return "7.0"
    deadline = time.time() + config["api_timeout"]
    while True:
        try:
            version = rpc(config, "apiinfo.version", [])
            print("Zabbix API is up, version {}".format(version))
            return version
        except SeedError as exc:
            if time.time() >= deadline:
                raise SeedError("the API never answered: {}".format(exc))
            time.sleep(5)


def login(config, dry_run):
    if dry_run:
        print("would log in as {}".format(config["user"]))
        return "dry-run-token"
    token = rpc(config, "user.login",
                {"username": config["user"], "password": config["password"]})
    print("logged in as {}".format(config["user"]))
    return token


def import_succeeded(result):
    """True when configuration.import did what was asked.

    A current server answers with per-entity counts and a `failed` tally; older
    ones answer with a bare boolean.
    """
    if result is True:
        return True
    if not result:
        return False
    if isinstance(result, dict) and result.get("failed"):
        return False
    return True


def import_failure(relative, source, config, detail):
    """The message a failed import prints: what broke, and the one-line fix."""
    match = re.search(r"^\s*version:\s*'?([0-9][0-9.]*)'?\s*$", source, re.MULTILINE)
    export_version = match.group(1) if match else "not found in the file"
    server = config.get("api_version") or "unknown"
    target = ".".join(server.split(".")[:2]) if re.match(r"^\d+\.\d+", server) else "the server version"
    if export_version == target:
        advice = ("The export version already matches the server, so the version is probably "
                  "not what broke: read the server's answer above. If it points at the format, "
                  "re-export the template from this server and replace the file.")
    else:
        advice = ("The exports here are written in 6.0 format, and a newer server converts "
                  "them forward on import. If that conversion does not fit, the fix is one line "
                  "in the export: set version: '{}' at the top of {} and run the seed again."
                  .format(target, relative))
    return (
        "the template import failed. This is the step that breaks first when the "
        "Zabbix version moves.\n"
        "  file: {relative}\n"
        "  version in the export: {export}\n"
        "  server version: {server}\n"
        "  the server answered: {detail}\n"
        "{advice}"
        .format(relative=relative, export=export_version, server=server, detail=detail,
                advice=advice))


def import_templates(config, token, dry_run):
    for relative in TEMPLATES:
        path = os.path.join(config["repo_root"], relative)
        with open(path, errors="replace") as handle:
            source = handle.read()
        if dry_run:
            print("would import {} ({} bytes)".format(relative, len(source)))
            continue
        try:
            result = rpc(config, "configuration.import",
                         {"format": "yaml", "rules": IMPORT_RULES, "source": source}, token)
        except SeedError as exc:
            raise SeedError(import_failure(relative, source, config, exc))
        if not import_succeeded(result):
            raise SeedError(import_failure(relative, source, config, "{}".format(result)))
        print("imported {}: {}".format(relative, result))


def ensure_host(config, token, dry_run):
    name = config["agent_host"]
    if dry_run:
        print("would create host {} with both templates and an agent interface".format(name))
        return
    existing = rpc(config, "host.get", {"output": ["hostid", "host"], "filter": {"host": [name]}},
                   token)
    if existing:
        print("host {} already exists ({})".format(name, existing[0]["hostid"]))
        return
    groups = rpc(config, "hostgroup.get", {"output": ["groupid"], "filter": {"name": ["Linux servers"]}},
                 token)
    if not groups:
        raise SeedError("the 'Linux servers' host group is missing, the import did not run")
    templates = rpc(config, "template.get", {"output": ["templateid"],
                                            "filter": {"host": ["NOC checks by agent",
                                                                "NOC trapper demo"]}}, token)
    if len(templates) < 2:
        raise SeedError("expected both templates after the import, found {}".format(len(templates)))
    created = rpc(config, "host.create", {
        "host": name,
        "name": name,
        "groups": [{"groupid": groups[0]["groupid"]}],
        "templates": [{"templateid": item["templateid"]} for item in templates],
        "interfaces": [{"type": 1, "main": 1, "useip": 1, "ip": "agent", "dns": "", "port": "10050"}],
        "tags": [{"tag": "demo", "value": "lab"}],
    }, token)
    print("created host {} ({})".format(name, created.get("hostids", ["?"])[0]))


def trapper_lines(config, dry_run):
    """`host key value` lines from the repo's collector, with the demo load value."""
    script = os.path.join(config["repo_root"], "scripts", "noc_checks.py")
    output = subprocess.run([sys.executable, script, "trapper", "--host", config["agent_host"]],
                            capture_output=True, text=True)
    if output.returncode != 0:
        raise SeedError("noc_checks.py trapper failed: {}".format(output.stderr.strip()))
    lines = []
    for line in output.stdout.strip().splitlines():
        fields = line.split(None, 2)
        if len(fields) == 3 and fields[1] == "noc.push.load.per.core":
            line = "{} {} {}".format(fields[0], fields[1], config["load_value"])
        lines.append(line)
    return lines


def push_values(config, lines, dry_run):
    sender = os.path.join(config["repo_root"], "scripts", "zabbix_sender.py")
    values = "\n".join(lines) + "\n"
    if dry_run:
        print("would push {} values to {}:{}".format(len(lines), config["trapper_server"],
                                                     config["trapper_port"]))
        print(values)
        return
    output = subprocess.run(
        [sys.executable, sender, "--server", config["trapper_server"],
         "--port", config["trapper_port"], "--input", "/dev/stdin"],
        input=values, capture_output=True, text=True)
    print(output.stdout.strip())
    if output.returncode != 0:
        raise SeedError("the sender failed: {}".format(output.stderr.strip()))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Seed the Zabbix demo stack.")
    parser.add_argument("--dry-run", action="store_true", help="print the steps, change nothing")
    args = parser.parse_args(argv)
    config = settings()
    print("repo root: {}".format(config["repo_root"]))
    try:
        config["api_version"] = wait_for_api(config, args.dry_run)
        token = login(config, args.dry_run)
        import_templates(config, token, args.dry_run)
        ensure_host(config, token, args.dry_run)
        lines = trapper_lines(config, args.dry_run)
        push_values(config, lines, args.dry_run)
    except SeedError as exc:
        print("seed: {}".format(exc), file=sys.stderr)
        return 1
    print()
    print("demo ready: Zabbix http://localhost:8080 (Admin), Grafana http://localhost:3000")
    print("open the 'Zabbix lab demo' dashboard: the pushed load of {} is above the "
          "template threshold, so one problem is open on purpose".format(config["load_value"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
