#!/usr/bin/env python3
"""Small Zabbix API toolkit for day-to-day NOC work.

Subcommands:
    import-hosts hosts.csv     Bulk-register hosts from a CSV inventory.
    maintenance NAME --hosts h1,h2 --duration 1h
                               Put hosts into a maintenance window.
    problem-report             Print a Markdown report of active problems.

Configuration through environment variables:
    ZABBIX_URL    API endpoint, default http://localhost:8080/api_jsonrpc.php
    ZABBIX_TOKEN  API token (required)

CSV format for import-hosts (header required):
    host,groups,templates,ip[,port]
    lab-linux-01,Linux servers,Linux by Zabbix agent,10.0.0.11
Separate multiple groups or templates with semicolons.

Stdlib only. Lab / learning project. Written by hand, inspired by the
official zabbix/python-zabbix-utils library; nothing copied from it.
"""

import argparse
import csv
import json
import os
import sys
import time
import urllib.request

SEVERITIES = {"0": "not classified", "1": "information", "2": "warning",
              "3": "average", "4": "high", "5": "disaster"}


def api(url, token, method, params, request_id=1):
    payload = {"jsonrpc": "2.0", "method": method, "params": params, "id": request_id}
    if token and method != "apiinfo.version":
        payload["auth"] = token
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json-rpc"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode())
    if "error" in data:
        raise SystemExit("API error on {}: {} {}".format(
            method, data["error"].get("message"), data["error"].get("data", "")))
    return data["result"]


def parse_duration(text):
    mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    return int(text[:-1]) * mult[text[-1].lower()]


def lookup(url, token, method, key, names):
    found = api(url, token, method, {"output": "extend", "filter": {"name": names}})
    by_name = {item["name"]: item[key] for item in found}
    missing = [n for n in names if n not in by_name]
    if missing:
        raise SystemExit("Not found via {}: {}".format(method, ", ".join(missing)))
    return by_name


def cmd_import_hosts(args):
    rows = list(csv.DictReader(args.csvfile))
    if not rows:
        raise SystemExit("CSV is empty")
    group_names, template_names = set(), set()
    for row in rows:
        group_names.update(g.strip() for g in row["groups"].split(";") if g.strip())
        template_names.update(t.strip() for t in row["templates"].split(";") if t.strip())
    groups = lookup(args.url, args.token, "hostgroup.get", "groupid", sorted(group_names))
    templates = lookup(args.url, args.token, "template.get", "templateid", sorted(template_names))

    existing = api(args.url, args.token, "host.get",
                   {"output": ["host"], "filter": {"host": [r["host"] for r in rows]}})
    existing_names = {h["host"] for h in existing}

    created, skipped = [], []
    for row in rows:
        host = row["host"].strip()
        if host in existing_names:
            skipped.append(host)
            continue
        params = {
            "host": host,
            "interfaces": [{
                "type": 1, "main": 1, "useip": 1,
                "ip": row["ip"].strip(), "dns": "",
                "port": (row.get("port") or "10050").strip(),
            }],
            "groups": [{"groupid": groups[g.strip()]} for g in row["groups"].split(";") if g.strip()],
            "templates": [{"templateid": templates[t.strip()]} for t in row["templates"].split(";") if t.strip()],
        }
        result = api(args.url, args.token, "host.create", params)
        created.append("{} (id {})".format(host, result["hostids"][0]))
    print("created: {}".format(len(created)))
    for line in created:
        print("  + {}".format(line))
    print("skipped (already exist): {}".format(len(skipped)))
    for line in skipped:
        print("  = {}".format(line))


def cmd_maintenance(args):
    hosts = api(args.url, args.token, "host.get",
                {"output": ["hostid", "host"], "filter": {"host": args.hosts.split(",")}})
    if not hosts:
        raise SystemExit("None of the hosts exist: {}".format(args.hosts))
    seconds = parse_duration(args.duration)
    now = int(time.time())
    params = {
        "name": args.name,
        "active_since": now,
        "active_till": now + seconds,
        "maintenance_type": 0,
        "hostids": [h["hostid"] for h in hosts],
        "timeperiods": [{"timeperiod_type": 0, "period": seconds}],
    }
    result = api(args.url, args.token, "maintenance.create", params)
    print("maintenance '{}' created (id {}) for {} host(s), {} seconds".format(
        args.name, result["maintenanceids"][0], len(hosts), seconds))


def cmd_problem_report(args):
    problems = api(args.url, args.token, "problem.get", {
        "output": ["eventid", "name", "severity", "clock"],
        "selectHosts": ["hostid", "name"],
        "sortfield": ["severity", "eventid"],
        "sortorder": "DESC",
    })
    now = int(time.time())
    counts = {}
    lines = ["# Zabbix problem report", "",
             "Generated at {} ({} active problem(s))".format(
                 time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(now)), len(problems)), "",
             "| Host | Problem | Severity | Age |", "|---|---|---|---|"]
    for problem in problems:
        severity = SEVERITIES.get(problem.get("severity", "0"), "unknown")
        counts[severity] = counts.get(severity, 0) + 1
        age = int((now - int(problem["clock"])) / 60)
        host_names = ", ".join(h.get("name", "?") for h in problem.get("hosts", [])) or "?"
        lines.append("| {} | {} | {} | {} min |".format(host_names, problem["name"], severity, age))
    lines += ["", "By severity: " + (", ".join("{} {}".format(v, k) for k, v in sorted(counts.items())) or "none")]
    report = "\n".join(lines)
    if args.output:
        with open(args.output, "w") as handle:
            handle.write(report + "\n")
        print("report written to {}".format(args.output))
    else:
        print(report)


def main():
    parser = argparse.ArgumentParser(description="Zabbix API toolkit")
    parser.add_argument("--url", default=os.environ.get("ZABBIX_URL", "http://localhost:8080/api_jsonrpc.php"))
    parser.add_argument("--token", default=os.environ.get("ZABBIX_TOKEN", ""))
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("import-hosts", help="bulk-register hosts from CSV")
    p.add_argument("csvfile", type=argparse.FileType("r"))
    p.set_defaults(func=cmd_import_hosts)

    p = sub.add_parser("maintenance", help="create a maintenance window")
    p.add_argument("name")
    p.add_argument("--hosts", required=True, help="comma-separated host names")
    p.add_argument("--duration", default="1h", help="e.g. 30m, 2h, 1d")
    p.set_defaults(func=cmd_maintenance)

    p = sub.add_parser("problem-report", help="Markdown report of active problems")
    p.add_argument("--output", help="write to a file instead of stdout")
    p.set_defaults(func=cmd_problem_report)

    args = parser.parse_args()
    if not args.token:
        raise SystemExit("Set ZABBIX_TOKEN or pass --token.")
    args.func(args)


if __name__ == "__main__":
    main()
