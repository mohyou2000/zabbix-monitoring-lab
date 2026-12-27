# Zabbix Monitoring Lab

> Lab / learning project built on a personal test environment. Not production work and contains no employer data.

A Zabbix stack that comes up with one command, plus the pieces a NOC works with day to day: templates with items and triggers, an agent 2 collector that reads Linux internals, a trapper sender for hosts where no agent fits, and an API toolkit.

Three things it is built around:

- A check that cannot read its source exits non-zero, so the item goes unsupported instead of reporting a quiet zero that looks healthy.
- The thresholds worth tuning are macros, not numbers buried in trigger expressions, and the demo pushes exactly one value over its threshold on purpose: one real open problem to look at, no filler noise.
- Nothing is clicked. Templates, dashboard, datasource, host and values all come from files, so the same stack comes up the same way on 7.0 or on the 8.0 exam-practice variant.

![What talks to what in the stack, and which file in this repo is responsible](docs/diagram-demo-stack.svg)

## One-command demo
```bash
make demo
```
Zabbix server, frontend and agent 2 come up with this repo's userparameter checks, Grafana comes up with the Zabbix datasource and dashboard provisioned from files, and a seed job imports the templates, creates the host and pushes live values. Nothing is clicked in the UI.

Zabbix http://localhost:8080 (Admin / zabbix) - Grafana http://localhost:3000, which opens straight on the demo dashboard read-only (sign in as admin / admin to edit). Both are bound to 127.0.0.1: the stack is reachable from this machine only. `make down` stops it, `make clean` wipes the volumes. The seed pushes one value above the template threshold on purpose, so there is a real open problem to look at. `docs/demo.md` covers what comes up, what the seed does and what can go wrong.

## The same lab on Zabbix 8.0 (exam practice)
```bash
make demo80
```
Same stack as `make demo`, on the Zabbix version the Certified Specialist exam runs: `docker-compose.8.0.yml` puts the server, frontend and agent 2 on the `alpine-8.0-latest` tags and moves the host ports to 8081 and 3001, so this stack runs beside the 7.0 lab instead of replacing it. It uses its own compose project (`zabbix80`), so its database and Grafana volume never touch the 7.0 ones. Zabbix http://localhost:8081 (Admin / zabbix) - Grafana http://localhost:3001. `make seed80` re-runs the seed, `make down80` stops it, `make clean80` wipes it. The 7.0 lab stays the default: nothing in the default path changed.

Two things decide whether the repo's own content carries over to 8.0, and both are settled in the files here rather than assumed. The agent's config file is mounted at `/etc/zabbix/zabbix_agent2.d/noc_checks.conf`, which both the 7.0 and the 8.0 agent 2 entrypoints include. The templates are exported in 6.0 format; Zabbix converts an older export forward on import, and the 8.0 import code carries the full 6.0 -> 7.4 converter chain, so the seed imports them as they are. The agent's base image tag is a build argument in `demo/agent/Dockerfile`, so the 8.0 file builds the same image against the 8.0 agent instead of the 7.0 one.

If the seed fails, the template import is the first thing to look at, because that is the step a version move breaks first: the exports here are in 6.0 format and the server converts them forward on import. The seed names the file it was importing, prints the server's answer and both versions, and `make seed80` repeats the fix at the end of the run: set the `version:` line at the top of that export to the server's version, then run `make seed80` again.

## Run
```bash
cp .env.example .env   # change the passwords
docker compose up -d
```
Web UI: http://localhost:8080 (default login Admin / zabbix, change it right away).

Every published port in the four compose files is bound to 127.0.0.1, so the stack answers on this machine only and `scripts/validate_compose.py` fails if that changes. The server's 10051 mapping exists for agents outside the compose network: an agent on another host needs it widened to the address that host reaches, deliberately, one line in `docker-compose.yml`.

`docs/architecture.md` walks the same picture service by service, including the HA variant.

## What I practice here
- Hosts, templates, items, triggers, actions
- Linux agent monitoring (CPU, memory, disk, network)
- Alert severity and trigger tuning to cut noise
- Automating host registration with the API (`scripts/add_host.py`)
- Quick API health check (`scripts/health_check.py`): version, host count, active problems by severity
- UserParameters and trapper items: pulling values from the host versus pushing them from a cron job

## Add a host with the API
```bash
export ZABBIX_URL=http://localhost:8080/api_jsonrpc.php
export ZABBIX_TOKEN=<api token created in the UI>
python3 scripts/add_host.py lab-linux-01 172.20.0.10 "Linux servers" "Linux by Zabbix agent"
```

## Zabbix templates
`templates/template_app_haproxy_by_agent.yaml`: original template that monitors HAProxy through the agent and `scripts/haproxy_stats.py` (stats socket, no HTTP page needed): process metrics, LLD discovery of frontends/backends/servers, per-proxy items and down/5xx triggers. Written by hand, inspired by the official Zabbix HAProxy template (zabbix/zabbix, templates/app/haproxy_http) which uses the HTTP stats page instead. No code copied.

`templates/template_app_fluentd_by_http.yaml`: monitors Fluentd via its monitor_agent HTTP API. LLD discovers output plugins; per-plugin retry count, buffer queue length and queued size with retry/buffer triggers. `templates/template_app_opensearch_by_http.yaml`: monitors OpenSearch over the REST API: cluster status/shards, LLD node discovery with per-node JVM heap, RAM, CPU and heap/red/yellow triggers. Both written by hand against the public API docs; inspired by zabbix/community-templates and the official elasticsearch_http template, nothing copied.

`templates/template_app_noc_checks_by_agent.yaml` and `templates/template_app_noc_trapper_demo.yaml` come with the userparameter checks described below.

`python3 scripts/validate_templates.py templates/*.yaml` checks template structure (UUIDs, key references, master items, trigger expressions) before importing, and runs on the saved HAProxy output in `tests/fixtures/` as well as the templates themselves.

## API toolkit
`scripts/zabbix_toolkit.py` automates day-to-day API work: bulk host registration from a CSV inventory (`import-hosts`), maintenance windows (`maintenance`), and a Markdown report of active problems (`problem-report`). Written by hand, inspired by the official zabbix/python-zabbix-utils library. Tested offline against `tests/mock_zabbix.py`, a mock JSON-RPC server that records every call (`python3 tests/test_toolkit.py`, 20 checks); point it at a real server with `--url`.

## Userparameters and trapper pushes
`scripts/noc_checks.py` collects what a NOC watches on a Linux host straight from /proc: load per core, zombie processes, conntrack table usage, open file handles, TCP sockets per state (with LLD discovery), inode usage and the age of a log file. `scripts/noc_checks.conf` holds the UserParameter lines. A check that cannot read its source exits non-zero, so the item goes unsupported instead of reporting a quiet zero.

`templates/template_app_noc_checks_by_agent.yaml` is the agent side: passive items, a discovery rule with one item prototype per socket state, and triggers for zombies, a filling conntrack table, the file handle limit, load, inodes and a log that went quiet. Every threshold is a macro.

For hosts where the agent cannot be installed, `scripts/zabbix_sender.py` pushes the same numbers to trapper items. It speaks the sender protocol (ZBXD header, little-endian length, JSON body) in pure Python, so the host needs only python3, and it reads the same `host key value` input file as the bundled `zabbix_sender`, in batches of `--chunk` values over one connection each. `templates/template_app_noc_trapper_demo.yaml` is the trapper side, with a heartbeat item and a nodata trigger: a trapper item only changes when a value arrives, so that trigger is how a push setup notices a sender that stopped.

Both halves run without a server. `python3 tests/test_noc_checks.py` drives the collector against the saved /proc tree in `tests/fixtures/proc_root` (35 checks, including the userparameter keys, the template items and the pushed keys staying in step). `python3 tests/test_sender.py` drives the sender against `tests/mock_trapper.py`, a mock trapper that reads the frame and records every value (32 checks: batching, the input file layout, a rejected value, a closed port, a response that is not a sender frame).

## High-availability stack
`docker-compose.ha.yml` runs native Zabbix server HA (6.0+): two server nodes against one PostgreSQL (one active, one standby), the frontend learns the active node from the database, and the agent reports to both nodes so monitoring survives a failover. `docs/ha-notes.md` explains the design and gives a failover test plan. Written by hand, inspired by the official zabbix/zabbix-docker compose files. `python3 scripts/validate_compose.py docker-compose.yml:.env.example docker-compose.ha.yml:.env.ha.example` checks both stacks (35 checks, no Docker needed); docs/ha-notes.md has the startup and failover test steps.

## Checks you can run here

```bash
make check
```

420 checks, none of which need Docker or a Zabbix server: the four compose files against their env files, including a check that every published port is bound to 127.0.0.1 (73), the validator's own tests against deliberately widened and duplicated ports (17), the five templates (138), the template validator's own tests against broken copies of one (19), the API toolkit against a mock JSON-RPC server (20), the NOC collector against a saved `/proc` tree (35), the trapper sender against a mock trapper (32), the HAProxy collector against saved `show stat` output and a TCP socket (20), and the demo stack and seed (66), including a server that refuses the template import. Needs `python3` and `PyYAML`.

## Other labs in this series

- [grafana-prometheus-lab](https://github.com/mohyou2000/grafana-prometheus-lab) - Provisioned Grafana with Prometheus and Zabbix datasources, dashboards as JSON, and an alert rule audit that runs on the files.
- [log-pipeline-lab](https://github.com/mohyou2000/log-pipeline-lab) - Fluentd to OpenSearch log pipeline, with the index template and dashboards kept in the repo and checked without OpenSearch.
- [ansible-zabbix-agent](https://github.com/mohyou2000/ansible-zabbix-agent) - Ansible role that rolls out Zabbix Agent 2 on Debian/Ubuntu, with host registration through the JSON-RPC API.
- [windows-server-virtualization-lab](https://github.com/mohyou2000/windows-server-virtualization-lab) - PowerShell for Hyper-V and PowerCLI inventory, with Python reviews that read the saved exports.

Each one stands alone: its own compose file or playbook, its own checks, nothing shared between them.
