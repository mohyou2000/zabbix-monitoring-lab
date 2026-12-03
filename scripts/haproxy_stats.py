#!/usr/bin/env python3
"""Collect HAProxy stats for Zabbix userparameters.

Reads HAProxy's "show stat" and "show info" over the stats socket (UNIX or
TCP) and prints either raw output (for Zabbix master items) or LLD discovery
JSON. Lab / learning project.

Zabbix agent 2 userparameter examples:

    UserParameter=haproxy.stats.raw,/usr/bin/python3 /etc/zabbix/scripts/haproxy_stats.py --socket /run/haproxy/admin.sock stats
    UserParameter=haproxy.info.raw,/usr/bin/python3 /etc/zabbix/scripts/haproxy_stats.py --socket /run/haproxy/admin.sock info
    UserParameter=haproxy.discovery,/usr/bin/python3 /etc/zabbix/scripts/haproxy_stats.py --socket /run/haproxy/admin.sock discover

For local testing without HAProxy, pass --file with a saved "show stat" or
"show info" output instead of a socket:

    haproxy_stats.py --file tests/fixtures/haproxy_show_stat.csv discover

Stdlib only.
"""

import argparse
import json
import socket
import sys

# Columns of the "show stat" CSV that matter for the template.
INTERESTING = [
    "pxname", "svname", "status", "scur", "smax", "slim",
    "stot", "bin", "bout", "rate", "hrsp_4xx", "hrsp_5xx",
    "check_status", "act", "bck", "qcur", "rtime",
]


def query_socket(command, unix_path=None, tcp=None):
    """Send one command to the HAProxy stats socket and read the reply."""
    if tcp:
        host, port = tcp.rsplit(":", 1)
        sock = socket.create_connection((host, int(port)), timeout=5)
    else:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(5)
        sock.connect(unix_path)
    try:
        sock.sendall((command + "\n").encode("utf-8"))
        chunks = []
        while True:
            data = sock.recv(65536)
            if not data:
                break
            chunks.append(data)
        return b"".join(chunks).decode("utf-8", errors="replace")
    finally:
        sock.close()


def parse_stat_csv(text):
    """Parse 'show stat' CSV text into a list of row dicts."""
    rows = []
    header = None
    for line in text.splitlines():
        if not line.strip():
            continue
        if line.startswith("# "):
            header = [c.strip() for c in line[2:].split(",")]
            continue
        if header is None:
            continue
        values = line.split(",")
        row = dict(zip(header, values))
        rows.append(row)
    return rows


def parse_info(text):
    """Parse 'show info' key: value output into a dict."""
    info = {}
    for line in text.splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            info[key.strip()] = value.strip()
    return info


def discovery_json(rows):
    """Build Zabbix LLD JSON from stat rows."""
    data = []
    for row in rows:
        pxname = row.get("pxname", "")
        svname = row.get("svname", "")
        if not pxname:
            continue
        if svname in ("FRONTEND", "BACKEND"):
            entity_type = svname
            name = pxname
        else:
            entity_type = "SERVER"
            name = "{}/{}".format(pxname, svname)
        data.append({
            "{#PXNAME}": pxname,
            "{#SVNAME}": svname,
            "{#TYPE}": entity_type,
            "{#NAME}": name,
        })
    return json.dumps({"data": data}, indent=2)


def main():
    parser = argparse.ArgumentParser(description="HAProxy stats collector for Zabbix")
    parser.add_argument("command", choices=["stats", "info", "discover"])
    parser.add_argument("--socket", help="path to the HAProxy UNIX stats socket")
    parser.add_argument("--tcp", help="TCP stats socket as host:port")
    parser.add_argument("--file", help="read saved output from a file instead of a socket (testing)")
    args = parser.parse_args()

    if args.file:
        with open(args.file) as handle:
            text = handle.read()
    else:
        if not args.socket and not args.tcp:
            sys.exit("Pass --socket or --tcp (or --file for testing).")
        command = "show info" if args.command == "info" else "show stat"
        text = query_socket(command, unix_path=args.socket, tcp=args.tcp)

    if args.command == "stats":
        sys.stdout.write(text)
    elif args.command == "info":
        print(json.dumps(parse_info(text), indent=2))
    else:
        print(discovery_json(parse_stat_csv(text)))


if __name__ == "__main__":
    main()
