#!/usr/bin/env python3
"""Quick health check against the Zabbix API.

Prints the API version, the number of monitored hosts, and the active
problems grouped by severity. Handy as a first check when you open a NOC
shift or after changing the lab stack.

Usage:
    export ZABBIX_URL=http://localhost:8080/api_jsonrpc.php
    export ZABBIX_TOKEN=<api token created in the UI>
    python3 scripts/health_check.py
    python3 scripts/health_check.py --json        # machine-readable output

Stdlib only, no pip install needed. Lab / learning project.
"""

import argparse
import json
import os
import sys
import urllib.request

SEVERITIES = {
    "0": "not classified",
    "1": "information",
    "2": "warning",
    "3": "average",
    "4": "high",
    "5": "disaster",
}


def call_api(url, token, method, params, request_id=1):
    """One JSON-RPC call against the Zabbix API."""
    payload = {
        "jsonrpc": "2.0",
        "method": method,
        "params": params,
        "id": request_id,
    }
    if token and method != "apiinfo.version":
        payload["auth"] = token
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json-rpc"}
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "error" in data:
        raise RuntimeError(
            "{}: {}".format(
                data["error"].get("message", "API error"),
                data["error"].get("data", ""),
            )
        )
    return data["result"]


def collect(url, token):
    """Return the health summary as a dict."""
    version = call_api(url, None, "apiinfo.version", [])
    hosts = call_api(url, token, "host.get", {"countOutput": True}, 2)
    problems = call_api(
        url,
        token,
        "problem.get",
        {"output": ["eventid", "name", "severity"], "recent": False},
        3,
    )
    by_severity = {}
    for problem in problems:
        label = SEVERITIES.get(problem.get("severity", "0"), "unknown")
        by_severity[label] = by_severity.get(label, 0) + 1
    return {
        "api_version": version,
        "monitored_hosts": int(hosts),
        "active_problems": len(problems),
        "problems_by_severity": by_severity,
    }


def main():
    parser = argparse.ArgumentParser(description="Zabbix API health check")
    parser.add_argument(
        "--url",
        default=os.environ.get("ZABBIX_URL", "http://localhost:8080/api_jsonrpc.php"),
        help="Zabbix API endpoint (default: $ZABBIX_URL or localhost lab)",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("ZABBIX_TOKEN", ""),
        help="Zabbix API token (default: $ZABBIX_TOKEN)",
    )
    parser.add_argument("--json", action="store_true", help="print raw JSON")
    args = parser.parse_args()

    if not args.token:
        sys.exit("Set ZABBIX_TOKEN or pass --token (create a token in the Zabbix UI).")

    summary = collect(args.url, args.token)
    if args.json:
        print(json.dumps(summary, indent=2))
        return
    print("Zabbix API version : {}".format(summary["api_version"]))
    print("Monitored hosts    : {}".format(summary["monitored_hosts"]))
    print("Active problems    : {}".format(summary["active_problems"]))
    for label, count in sorted(summary["problems_by_severity"].items()):
        print("  {:<15} {}".format(label, count))


if __name__ == "__main__":
    main()
