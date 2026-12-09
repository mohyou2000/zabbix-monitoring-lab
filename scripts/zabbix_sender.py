#!/usr/bin/env python3
"""Send values to a Zabbix trapper in pure Python.

The sender protocol is a short frame: the magic bytes ZBXD\\x01, the payload
length as a little-endian 64-bit integer, then a JSON body describing the
values. This script builds that frame itself, so a host needs nothing but
python3 to fill trapper items - the same job the bundled zabbix_sender binary
does, and it reads the same input file layout, so either one can drive the
same file.

    zabbix_sender.py --server 127.0.0.1 --host web01 noc.push.heartbeat=1
    zabbix_sender.py --server 127.0.0.1 --host web01 --input /tmp/values.txt
    zabbix_sender.py --server 127.0.0.1 --host web01 --dry-run --input values.txt

Input file lines are `host key value` (the value may contain spaces) or
`key=value` when --host is given. Blank lines and lines starting with # are
skipped. Values are sent in batches of --chunk items, one connection each.

The trapper answers with an info line like "processed: 1; failed: 0; total: 1".
A rejected value is counted but not named, so the failure path reports how
many values the server refused, not which one.

Exit codes: 0 the server accepted every value, 1 transport or protocol
error, 2 the server rejected at least one value.

Lab / learning project. Stdlib only.
"""

import argparse
import json
import socket
import struct
import sys
import time

MAGIC = b"ZBXD\x01"
DEFAULT_PORT = 10051
DEFAULT_CHUNK = 250


class SendError(Exception):
    """Transport or protocol problem: the values were not accepted."""


class InputError(Exception):
    """A value line could not be parsed."""


def frame(payload):
    """Wrap a request dict in the sender frame."""
    body = json.dumps(payload, separators=(",", ":")).encode()
    return MAGIC + struct.pack("<Q", len(body)) + body


def parse_response(raw):
    """Return the info string from a sender response frame."""
    if len(raw) < 13 or not raw.startswith(MAGIC):
        raise SendError("response is not a Zabbix sender frame: {!r}".format(raw[:40]))
    length = struct.unpack("<Q", raw[5:13])[0]
    body = raw[13:13 + length]
    if len(body) < length:
        raise SendError("short response: header promised {} bytes, got {}".format(length, len(body)))
    try:
        parsed = json.loads(body.decode())
    except ValueError as exc:
        raise SendError("response body is not JSON: {}".format(exc))
    if parsed.get("response") != "success":
        raise SendError("server answered {!r}".format(parsed.get("response")))
    return parsed.get("info", "")


def parse_counts(info):
    """Pull processed/failed out of the info line."""
    processed = failed = 0
    for part in info.split(";"):
        name, _, value = part.partition(":")
        name = name.strip().lower()
        if name in ("processed", "failed"):
            try:
                number = int(value.strip() or 0)
            except ValueError:
                raise SendError("cannot read the count in {!r}".format(part.strip()))
            if name == "processed":
                processed = number
            else:
                failed = number
    return processed, failed


def send_batch(server, port, items, timeout):
    """Send one batch over its own connection and return the info string."""
    request = frame({"request": "sender data", "data": items})
    try:
        with socket.create_connection((server, port), timeout=timeout) as sock:
            sock.sendall(request)
            received = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                received += chunk
                if len(received) >= 13:
                    wanted = 13 + struct.unpack("<Q", received[5:13])[0]
                    if len(received) >= wanted:
                        break
    except OSError as exc:
        raise SendError("cannot talk to {}:{}: {}".format(server, port, exc))
    return parse_response(received)


def parse_line(line, number, default_host):
    """One input line as an item dict, or None for a comment or blank line."""
    text = line.strip()
    if not text or text.startswith("#"):
        return None
    fields = text.split(None, 2)
    if len(fields) == 3:
        return {"host": fields[0], "key": fields[1], "value": fields[2]}
    if len(fields) == 1 and "=" in fields[0]:
        key, _, value = fields[0].partition("=")
        if not default_host:
            raise InputError("line {}: no host for '{}', pass --host or use 'host key value'".format(
                number, text))
        return {"host": default_host, "key": key, "value": value}
    raise InputError("line {}: expected 'host key value' or 'key=value', got '{}'".format(number, text))


def read_items(path, default_host):
    items = []
    with open(path, errors="replace") as handle:
        for number, line in enumerate(handle, 1):
            item = parse_line(line, number, default_host)
            if item:
                items.append(item)
    return items


def build_parser():
    parser = argparse.ArgumentParser(description="Send values to a Zabbix trapper.")
    parser.add_argument("--server", default="127.0.0.1", help="trapper address (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT,
                        help="trapper port (default {})".format(DEFAULT_PORT))
    parser.add_argument("--host", help="host name for key=value arguments and input lines")
    parser.add_argument("--input", help="file with 'host key value' or 'key=value' lines")
    parser.add_argument("--chunk", type=int, default=DEFAULT_CHUNK,
                        help="values per request (default {})".format(DEFAULT_CHUNK))
    parser.add_argument("--timeout", type=float, default=10.0, help="socket timeout in seconds")
    parser.add_argument("--dry-run", action="store_true", help="print the payloads, send nothing")
    parser.add_argument("values", nargs="*", help="key=value pairs")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.chunk < 1:
        print("zabbix_sender: --chunk must be at least 1", file=sys.stderr)
        return 1

    items = []
    try:
        for value in args.values:
            item = parse_line(value, 0, args.host)
            if item:
                items.append(item)
        if args.input:
            items.extend(read_items(args.input, args.host))
    except (InputError, OSError) as exc:
        print("zabbix_sender: {}".format(exc), file=sys.stderr)
        return 1
    if not items:
        print("zabbix_sender: nothing to send, give key=value pairs or --input FILE", file=sys.stderr)
        return 1

    # Every value carries the clock it was collected at, as zabbix_sender does.
    clock = int(time.time())
    for item in items:
        item.setdefault("clock", clock)

    batches = [items[start:start + args.chunk] for start in range(0, len(items), args.chunk)]
    if args.dry_run:
        for number, batch in enumerate(batches, 1):
            print(json.dumps({"request": "sender data", "data": batch}, indent=2))
            print("# batch {} of {}: {} value(s)".format(number, len(batches), len(batch)),
                  file=sys.stderr)
        return 0

    processed = failed = 0
    try:
        for number, batch in enumerate(batches, 1):
            info = send_batch(args.server, args.port, batch, args.timeout)
            batch_processed, batch_failed = parse_counts(info)
            processed += batch_processed
            failed += batch_failed
            print("batch {}: {} value(s), server said {}".format(number, len(batch), info or "nothing"))
    except SendError as exc:
        print("zabbix_sender: {}".format(exc), file=sys.stderr)
        return 1

    print("sent {} value(s) in {} request(s): {} accepted, {} rejected".format(
        len(items), len(batches), processed, failed))
    return 2 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
