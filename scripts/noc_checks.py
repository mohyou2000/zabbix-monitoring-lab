#!/usr/bin/env python3
"""NOC checks for Zabbix agent userparameters.

What a NOC watches on a Linux host, read from /proc and the filesystem and
printed the way Zabbix wants it: one value for a passive item, or LLD JSON
for a discovery rule.

    noc_checks.py discovery                  LLD JSON of TCP socket states
    noc_checks.py tcp-state TIME_WAIT        sockets in that state
    noc_checks.py conntrack                  conntrack table usage, percent
    noc_checks.py file-nr                    open file handles, percent of max
    noc_checks.py load-per-core              load average 1m divided by CPUs
    noc_checks.py zombies                    processes in state Z
    noc_checks.py log-age /var/log/syslog    seconds since the file changed
    noc_checks.py inode-percent /var/log     inode usage of that filesystem
    noc_checks.py all                        every metric as key=value
    noc_checks.py trapper --host web01       noc.push.* key=value lines plus
                                             a heartbeat, for zabbix_sender.py

--root points the /proc lookups at a saved copy of the tree, so the checks
run against fixtures without touching the host:

    noc_checks.py --root tests/fixtures/proc_root all

A check that cannot read its source exits 1 with the reason on stderr, which
makes the item unsupported in Zabbix instead of reporting a quiet zero.

UserParameter lines: see noc_checks.conf next to this file.

Lab / learning project. Stdlib only.
"""

import argparse
import json
import os
import re
import sys
import time

# Socket states from include/net/tcp_states.h, as they appear in /proc/net/tcp.
TCP_STATES = {
    "01": "ESTABLISHED",
    "02": "SYN_SENT",
    "03": "SYN_RECV",
    "04": "FIN_WAIT1",
    "05": "FIN_WAIT2",
    "06": "TIME_WAIT",
    "07": "CLOSE",
    "08": "CLOSE_WAIT",
    "09": "LAST_ACK",
    "0A": "LISTEN",
    "0B": "CLOSING",
    "0C": "NEW_SYN_RECV",
}

# Fixed keys for the states worth a plain item; everything else is OTHER.
TCP_METRIC_KEYS = [
    ("ESTABLISHED", "noc.tcp.established"),
    ("TIME_WAIT", "noc.tcp.time_wait"),
    ("CLOSE_WAIT", "noc.tcp.close_wait"),
    ("LISTEN", "noc.tcp.listen"),
    ("SYN_SENT", "noc.tcp.syn_sent"),
    ("OTHER", "noc.tcp.other"),
]

TRAPPER_PREFIX = "noc.push."


class CheckError(Exception):
    """A check could not read its source; the Zabbix item is unsupported."""


def proc_path(root, *parts):
    """Path inside /proc, or inside the saved tree when --root is given."""
    return os.path.join(root or "/", "proc", *parts)


def read_text(path):
    try:
        with open(path, errors="replace") as handle:
            return handle.read()
    except OSError as exc:
        raise CheckError("cannot read {}: {}".format(path, exc.strerror or exc))


def read_int(path):
    text = read_text(path).strip()
    try:
        return int(text)
    except ValueError:
        raise CheckError("{} does not contain a number: {!r}".format(path, text))


def tcp_state_counts(root):
    """Sockets per state across /proc/net/tcp and tcp6."""
    counts = {}
    for name in ("tcp", "tcp6"):
        path = proc_path(root, "net", name)
        try:
            text = read_text(path)
        except CheckError:
            if name == "tcp":
                raise
            continue  # IPv6 can be switched off on the host
        for line in text.splitlines()[1:]:
            fields = line.split()
            if len(fields) < 4:
                continue
            state = TCP_STATES.get(fields[3].upper(), "OTHER")
            counts[state] = counts.get(state, 0) + 1
    return counts


def tcp_state(name, root):
    wanted = name.upper()
    # FIN_WAIT1 and FIN_WAIT2 carry a digit, so digits are allowed here.
    if not re.fullmatch(r"[A-Z0-9_]+", wanted):
        raise CheckError("state name may only hold letters, digits and underscores: {!r}".format(name))
    known = set(TCP_STATES.values()) | {"OTHER"}
    if wanted not in known:
        raise CheckError("unknown TCP state {!r}, known states: {}".format(
            wanted, ", ".join(sorted(known))))
    return counts_value(tcp_state_counts(root), wanted)


def counts_value(counts, state):
    if state == "OTHER":
        return sum(n for name, n in counts.items() if name not in dict(TCP_METRIC_KEYS))
    return counts.get(state, 0)


def conntrack_percent(root):
    count = read_int(proc_path(root, "sys", "net", "netfilter", "nf_conntrack_count"))
    maximum = read_int(proc_path(root, "sys", "net", "netfilter", "nf_conntrack_max"))
    if maximum <= 0:
        raise CheckError("nf_conntrack_max is {}".format(maximum))
    return "{:.2f}".format(100.0 * count / maximum)


def file_nr_percent(root):
    fields = read_text(proc_path(root, "sys", "fs", "file-nr")).split()
    try:
        numbers = [int(field) for field in fields]
    except ValueError:
        raise CheckError("/proc/sys/fs/file-nr is not all numbers: {!r}".format(" ".join(fields)))
    if len(numbers) >= 3:
        # Older kernels: allocated, unused, max. The middle field is always 0 now.
        used, maximum = numbers[0] - numbers[1], numbers[2]
    elif len(numbers) == 2:
        used, maximum = numbers
    else:
        raise CheckError("/proc/sys/fs/file-nr has {} field(s): {!r}".format(
            len(numbers), " ".join(fields)))
    if maximum <= 0:
        raise CheckError("file handle maximum is {}".format(maximum))
    return "{:.2f}".format(100.0 * used / maximum)


def cpu_count(root):
    try:
        cpuinfo = read_text(proc_path(root, "cpuinfo"))
    except CheckError:
        cpuinfo = ""
    count = sum(1 for line in cpuinfo.splitlines() if line.strip().startswith("processor"))
    if count:
        return count
    stat = read_text(proc_path(root, "stat"))
    return sum(1 for line in stat.splitlines()
               if line.startswith("cpu") and line[3:4].isdigit())


def load_per_core(root):
    try:
        load1 = float(read_text(proc_path(root, "loadavg")).split()[0])
    except (IndexError, ValueError):
        raise CheckError("/proc/loadavg does not start with a number")
    cpus = cpu_count(root)
    if cpus <= 0:
        raise CheckError("no CPUs found in /proc/cpuinfo or /proc/stat")
    return "{:.2f}".format(load1 / cpus)


def zombie_count(root):
    proc_dir = proc_path(root)
    try:
        entries = os.listdir(proc_dir)
    except OSError as exc:
        raise CheckError("cannot list {}: {}".format(proc_dir, exc.strerror or exc))
    zombies = 0
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            stat = read_text(os.path.join(proc_dir, entry, "stat"))
        except CheckError:
            continue  # the process exited while we were reading
        # Field 2 is the command in parentheses and may itself hold spaces and
        # parentheses, so the state is the first field after the last ')'.
        tail = stat.rpartition(")")[2].split()
        if tail[:1] == ["Z"]:
            zombies += 1
    return zombies


def log_age(path):
    try:
        modified = os.stat(path).st_mtime
    except OSError as exc:
        raise CheckError("cannot stat {}: {}".format(path, exc.strerror or exc))
    return max(int(time.time() - modified), 0)


def inode_percent(path):
    try:
        stats = os.statvfs(path)
    except OSError as exc:
        raise CheckError("cannot stat filesystem of {}: {}".format(path, exc.strerror or exc))
    if stats.f_files == 0:
        raise CheckError("{} reports no inodes".format(path))
    used = stats.f_files - stats.f_ffree
    return "{:.2f}".format(100.0 * used / stats.f_files)


def discovery(root):
    counts = tcp_state_counts(root)
    states = sorted(name for name in counts if name != "OTHER")
    return json.dumps({"data": [{"{#TCP_STATE}": state} for state in states]})


def collect_all(root):
    """Every metric as (key, value), skipping the ones whose source is absent."""
    values = []
    for key, function in [
        ("noc.load.per.core", lambda: load_per_core(root)),
        ("noc.process.zombies", lambda: zombie_count(root)),
        ("noc.conntrack.used.pct", lambda: conntrack_percent(root)),
        ("noc.files.used.pct", lambda: file_nr_percent(root)),
    ]:
        try:
            values.append((key, function()))
        except CheckError as exc:
            print("# {} unavailable: {}".format(key, exc), file=sys.stderr)

    try:
        counts = tcp_state_counts(root)
    except CheckError as exc:
        for _, key in TCP_METRIC_KEYS:
            print("# {} unavailable: {}".format(key, exc), file=sys.stderr)
        return values
    for state, key in TCP_METRIC_KEYS:
        values.append((key, counts_value(counts, state)))
    return values


def trapper_lines(root, host):
    """`host key value` lines for zabbix_sender.py, plus a heartbeat."""
    lines = ["{} {}heartbeat 1".format(host, TRAPPER_PREFIX)]
    for key, value in collect_all(root):
        lines.append("{} {}{} {}".format(host, TRAPPER_PREFIX, key.split(".", 1)[1], value))
    return lines


def build_parser():
    parser = argparse.ArgumentParser(
        description="NOC checks for Zabbix agent userparameters.")
    parser.add_argument("--root", help="read /proc from this directory instead of /")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("discovery", help="LLD JSON of the TCP socket states present")
    state = commands.add_parser("tcp-state", help="sockets in one TCP state")
    state.add_argument("state", help="ESTABLISHED, TIME_WAIT, CLOSE_WAIT, ...")
    commands.add_parser("conntrack", help="conntrack table usage, percent")
    commands.add_parser("file-nr", help="open file handles, percent of the maximum")
    commands.add_parser("load-per-core", help="load average 1m divided by CPU count")
    commands.add_parser("zombies", help="processes in state Z")
    age = commands.add_parser("log-age", help="seconds since the file last changed")
    age.add_argument("path")
    inode = commands.add_parser("inode-percent", help="inode usage of a filesystem")
    inode.add_argument("path")
    commands.add_parser("all", help="every metric as key=value")
    trapper = commands.add_parser("trapper", help="host key value lines for zabbix_sender.py")
    trapper.add_argument("--host", required=True, help="host name as it appears in Zabbix")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    root = args.root
    try:
        if args.command == "discovery":
            print(discovery(root))
        elif args.command == "tcp-state":
            print(tcp_state(args.state, root))
        elif args.command == "conntrack":
            print(conntrack_percent(root))
        elif args.command == "file-nr":
            print(file_nr_percent(root))
        elif args.command == "load-per-core":
            print(load_per_core(root))
        elif args.command == "zombies":
            print(zombie_count(root))
        elif args.command == "log-age":
            print(log_age(args.path))
        elif args.command == "inode-percent":
            print(inode_percent(args.path))
        elif args.command == "all":
            for key, value in collect_all(root):
                print("{} {}".format(key, value))
        elif args.command == "trapper":
            for line in trapper_lines(root, args.host):
                print(line)
    except CheckError as exc:
        print("noc_checks: {}".format(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
