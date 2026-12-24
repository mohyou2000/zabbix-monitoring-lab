# How the pieces fit together

One page to keep the moving parts straight: what talks to what, which file is
responsible, and which parts are a file in this repo rather than a running
service.

## The base stack

```
        two ways in:
          - agent 2 reads UserParameters from scripts/noc_checks.conf and runs
            scripts/noc_checks.py on the host
          - scripts/zabbix_sender.py pushes the same keys straight to port 10051
            where no agent can be installed
                                       |
                                       v
        +--------------------------------------------------------------+
        | server   zabbix-server-pgsql, port 10051                     |
        | templates/*.yaml define the items, triggers,                 |
        | discovery rules and macros                                   |
        +--------------------------------------------------------------+
                                       |
                                       v
        +--------------------------------------------------------------+
        | db   PostgreSQL 16                                           |
        | history, trends, configuration                               |
        +--------------------------------------------------------------+
                                       ^
                                       |
        +--------------------------------------------------------------+
        | web   zabbix-web-nginx, port 8080                            |
        | the UI and the only door for API calls                       |
        +--------------------------------------------------------------+
                                       ^
                                       |
        +--------------------------------------------------------------+
        | API clients run from your machine:                           |
        |   scripts/zabbix_toolkit.py   import, maintenance, report    |
        |   scripts/add_host.py         register one host              |
        |   scripts/health_check.py     version, hosts, problems       |
        +--------------------------------------------------------------+
```

Every published port in the three compose files is bound to 127.0.0.1, so the
stack answers on this machine only. The server's 10051 mapping is there for an
agent outside the compose network; the agent inside the stack reaches the
server by service name, so widening that mapping is only needed for an external
host, and it should be a deliberate edit rather than a default.

The agent never talks to the database, and the API clients never talk to the
agent: everything goes through the server, and the frontend is the only door
for API calls. That is why the toolkit needs only `ZABBIX_URL` and
`ZABBIX_TOKEN`, and why an agent host needs the server address and nothing
else. `docker-compose.yml` is the whole of this picture: `db`, `server`, `web`,
`agent`.

## The demo variant

```
        +--------------------------------------------------------------+
        | docker-compose.demo.yml                                      |
        |                                                              |
        | db  <-  server  <-  agent (this repo's collector)            |
        |           ^                                                  |
        |           |   seed: import templates, create host,           |
        |           |         push one value above a threshold         |
        |           |                                                  |
        |         web  <--  grafana (Zabbix plugin datasource,         |
        |                     dashboard from demo/grafana/)            |
        +--------------------------------------------------------------+
```

The demo adds two things to the base stack: a `seed` job that does the setup no
one wants to click through by hand, and Grafana reading the same server through
the Zabbix plugin. `docs/demo.md` lists the services and the URLs.

## The high-availability variant

```
        +--------------------------------------------------------------+
        | server A (active)        server B (standby)                  |
        |         \                /                                   |
        |          \              /                                    |
        |           +---- db ----+      web reads the active node      |
        |           |            |      from the database              |
        |           +------------+                                     |
        |                                                              |
        | agent  -->  reports to both server nodes                     |
        +--------------------------------------------------------------+
```

`docker-compose.ha.yml` and `docs/ha-notes.md` cover this one. The failover
steps are written down there because a two-node setup is easy to get wrong.

## Which file does what

| File | Job |
| --- | --- |
| `docker-compose.yml` | base stack: db, server, web, agent |
| `docker-compose.ha.yml` | two server nodes over one database |
| `docker-compose.demo.yml` | base stack plus Grafana and the seed job |
| `templates/*.yaml` | what is monitored: items, triggers, discovery, macros |
| `scripts/noc_checks.py` and `.conf` | collector for the things a NOC watches on a Linux host |
| `scripts/zabbix_sender.py` | pushes the same keys where an agent cannot be installed |
| `scripts/haproxy_stats.py` | HAProxy stats and discovery for userparameters |
| `scripts/zabbix_toolkit.py` | bulk host import, maintenance windows, problem reports |
| `scripts/add_host.py` | one host, the smallest API call worth keeping |
| `scripts/health_check.py` | first look after a change: version, host count, problems |
| `demo/seed/seed.py` | makes the demo show something without manual clicks |
| `demo/grafana/` | datasource, dashboard and provisioning for the demo |
| `scripts/validate_compose.py` | checks the three compose files against their env files |
| `scripts/validate_templates.py` | checks the templates before they reach a server |

## What runs without a server

`make check` covers the file-level side: the compose files and the validator's
own tests against deliberately broken ones, the templates and their validator's tests, the API toolkit
against a mock JSON-RPC server, the collector against a saved `/proc` tree, the
sender against a mock trapper, the HAProxy collector against saved `show stat`
output and a TCP stats socket, and the demo stack's own wiring. None of it
needs Docker or a Zabbix server, which is what makes it usable in a plain
checkout.
