# Zabbix server HA lab notes

Lab / learning project. Written by hand, inspired by the official
zabbix/zabbix-docker compose files. Config-validated only: this stack was
never started here (no Docker in the authoring environment), so run it in
your own lab first.

## How native Zabbix HA works

Since Zabbix 6.0 the server has built-in HA. Every server process registers
itself in the `ha_node` database table with its `ZBX_HANODENAME`. Exactly one
node is active at a time; the others are standby and take over within about a
minute if the active node stops reporting (heartbeat). The web frontend reads
the same table, so it always talks to the active node without a load balancer.

## What this stack runs

- `db`: one PostgreSQL (a real setup would make the DB redundant too; the lab
  keeps it single to stay small).
- `server-node1`, `server-node2`: the HA pair. Same database, different
  `ZBX_HANODENAME` and `ZBX_NODEADDRESS`.
- `web`: nginx frontend pointing at both nodes.
- `agent`: agent 2 with both nodes in `ZBX_SERVER_ACTIVE` so active checks
  survive a failover.

## Things to verify in your own lab

1. `docker compose -f docker-compose.ha.yml --env-file .env.ha up -d`
2. In the UI: Reports > System information shows one active and one standby
   node.
3. `docker compose stop server-node1` and watch node2 take over; the UI keeps
   working and the agent keeps sending.
4. Start node1 again: it joins as standby.
5. Check the exact env var spellings against the zabbix-docker docs for the
   image tag you run; they change between major versions.
