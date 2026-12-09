#!/usr/bin/env python3
"""Mock Zabbix trapper for offline testing of scripts/zabbix_sender.py.

Speaks the sender protocol: reads the ZBXD\\x01 frame, parses the JSON body,
appends the request to a state file and answers with the info line a real
server returns. --reject-key makes that key count as failed, --garbage
answers with something that is not a sender frame, so the client's error
paths can be exercised too.

    python3 tests/mock_trapper.py --port 10051 --state /tmp/trapper.jsonl
    python3 tests/mock_trapper.py --port 10051 --state /tmp/t.jsonl \\
        --reject-key noc.push.heartbeat

The state file has one JSON line per request: the request name, the first
five header bytes, and the items the client sent.

Lab / learning project. Stdlib only.
"""

import argparse
import json
import socketserver
import struct

MAGIC = b"ZBXD\x01"
STATE_PATH = None
REJECT_KEYS = set()
GARBAGE = False


def record(entry):
    with open(STATE_PATH, "a") as handle:
        handle.write(json.dumps(entry) + "\n")


def read_exactly(sock, size):
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            break
        data += chunk
    return data


class TrapperHandler(socketserver.BaseRequestHandler):
    """One request per connection, like the real trapper."""

    def handle(self):
        header = read_exactly(self.request, 13)
        if len(header) < 13 or not header.startswith(MAGIC):
            record({"error": "bad header", "header": header.hex()})
            return
        length = struct.unpack("<Q", header[5:13])[0]
        body = read_exactly(self.request, length)
        if len(body) < length:
            record({"error": "short body", "declared": length, "got": len(body)})
            return
        try:
            request = json.loads(body.decode())
        except ValueError:
            record({"error": "body is not JSON", "body": body.decode(errors="replace")})
            return

        items = request.get("data") or []
        record({"request": request.get("request"), "magic": header[:5].hex(), "items": items})

        if GARBAGE:
            self.request.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
            return

        processed = failed = 0
        for item in items:
            if item.get("key") in REJECT_KEYS:
                failed += 1
            else:
                processed += 1
        info = "processed: {}; failed: {}; total: {}; seconds spent: 0.000123".format(
            processed, failed, len(items))
        payload = json.dumps({"response": "success", "info": info}).encode()
        self.request.sendall(MAGIC + struct.pack("<Q", len(payload)) + payload)


class TrapperServer(socketserver.TCPServer):
    allow_reuse_address = True


def main():
    global STATE_PATH, GARBAGE
    parser = argparse.ArgumentParser(description="Mock Zabbix trapper for sender tests.")
    parser.add_argument("--port", type=int, default=10051)
    parser.add_argument("--state", required=True, help="file to append received requests to")
    parser.add_argument("--reject-key", action="append", default=[],
                        help="count values for this key as failed (repeatable)")
    parser.add_argument("--garbage", action="store_true",
                        help="answer with a non-protocol payload")
    args = parser.parse_args()
    STATE_PATH = args.state
    REJECT_KEYS.update(args.reject_key)
    GARBAGE = args.garbage

    with TrapperServer(("127.0.0.1", args.port), TrapperHandler) as server:
        print("mock trapper listening on 127.0.0.1:{}".format(args.port), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
