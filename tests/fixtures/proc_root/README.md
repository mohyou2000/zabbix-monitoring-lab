# Saved /proc tree

A small copy of the files `scripts/noc_checks.py` reads, so the checks can be
exercised without the host they came from:

    python3 scripts/noc_checks.py --root tests/fixtures/proc_root all

Values here on purpose:

- `proc/net/tcp` + `tcp6`: 10 sockets - 4 ESTABLISHED, 2 TIME_WAIT,
  2 LISTEN, 1 CLOSE_WAIT, 1 SYN_SENT.
- `proc/sys/fs/file-nr`: 2400 of 102400 handles used (2.34%).
- `proc/sys/net/netfilter/nf_conntrack_count` / `_max`: 12500 of 65536 (19.07%).
- `proc/loadavg`: 1.72 with 4 CPUs in `proc/cpuinfo` (0.43 per core).
- `proc/1235/stat` and `proc/1236/stat`: two zombies; 1236 has parentheses
  and spaces in its command name, which is what the state parser has to cope
  with.

Lab / learning project.
