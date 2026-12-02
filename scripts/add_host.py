#!/usr/bin/env python3
"""Register a host in Zabbix through the JSON-RPC API (Zabbix 7.0 token auth)."""
import json, os, sys, urllib.request

URL = os.environ["ZABBIX_URL"]
TOKEN = os.environ["ZABBIX_TOKEN"]


def call(method, params):
    req = urllib.request.Request(
        URL,
        data=json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": 1}).encode(),
        headers={"Content-Type": "application/json-rpc", "Authorization": f"Bearer {TOKEN}"},
    )
    with urllib.request.urlopen(req) as r:
        out = json.load(r)
    if "error" in out:
        sys.exit(f"API error: {out['error']}")
    return out["result"]


def main(name, ip, group, template):
    gid = call("hostgroup.get", {"filter": {"name": [group]}})
    gid = gid[0]["groupid"] if gid else call("hostgroup.create", {"name": group})["groupids"][0]
    tid = call("template.get", {"filter": {"name": [template]}})[0]["templateid"]
    res = call("host.create", {
        "host": name,
        "interfaces": [{"type": 1, "main": 1, "useip": 1, "ip": ip, "dns": "", "port": "10050"}],
        "groups": [{"groupid": gid}],
        "templates": [{"templateid": tid}],
    })
    print("created host id", res["hostids"][0])


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit("usage: add_host.py NAME IP GROUP TEMPLATE")
    main(*sys.argv[1:])
