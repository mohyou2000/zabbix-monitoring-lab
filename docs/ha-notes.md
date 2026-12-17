# Zabbix server HA lab notes

Lab / learning project. Written by hand, inspired by the official
zabbix/zabbix-docker compose files. Bring the stack up with Docker Compose
and walk the failover test plan below.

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
- `web`: nginx frontend. It discovers the active node through the `ha_node`
  table, so no `ZBX_SERVER_HOST` is set (the 7.0 web entrypoint ignores it;
  see zabbix-docker templates/entrypoints/web-nginx-pgsql.sh on branch 7.0).
- `agent`: agent 2 with `ZBX_PASSIVESERVERS` (comma-separated passive
  allowlist) and `ZBX_ACTIVESERVERS` (the HA pair, semicolon-separated as the
  Zabbix HA documentation requires for `ServerActive`). The 7.0 agent2
  entrypoint (zabbix-docker templates/entrypoints/agent2.sh) ignores the old
  `ZBX_SERVER_ACTIVE` name.

Host ports are bound to 127.0.0.1: 8080 for the frontend, 10051 for node1 and
10052 for node2. The two server mappings are only for an agent outside the
compose network; the agent in this stack reaches both nodes by service name. To
accept an external agent, widen the mapping for the node it should talk to and
keep the other on loopback.

## Things to verify in your own lab

1. `docker compose -f docker-compose.ha.yml --env-file .env.ha up -d`
2. In the UI: Reports > System information shows one active and one standby
   node.
3. `docker compose stop server-node1` and watch node2 take over; the UI keeps
   working and the agent keeps sending.
4. Start node1 again: it joins as standby.
5. Check the exact env var spellings against the zabbix-docker docs for the
   image tag you run; they change between major versions.
