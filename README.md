# Zabbix Monitoring Lab

> Lab / learning project built on a personal test environment. Not production work and contains no employer data.

A Docker Compose lab to practice Zabbix: server, web UI, PostgreSQL, and a local agent. Includes a Python script that registers hosts through the Zabbix API.

## Run
```bash
cp .env.example .env   # change the passwords
docker compose up -d
```
Web UI: http://localhost:8080 (default login Admin / zabbix, change it right away).

## What I practice here
- Hosts, templates, items, triggers, actions
- Linux agent monitoring (CPU, memory, disk, network)
- Alert severity and trigger tuning to cut noise
- Automating host registration with the API (`scripts/add_host.py`)
- Quick API health check (`scripts/health_check.py`): version, host count, active problems by severity

## Add a host with the API
```bash
export ZABBIX_URL=http://localhost:8080/api_jsonrpc.php
export ZABBIX_TOKEN=<api token created in the UI>
python3 scripts/add_host.py lab-linux-01 172.20.0.10 "Linux servers" "Linux by Zabbix agent"
```

## Zabbix templates
`templates/template_app_haproxy_by_agent.yaml`: original template that monitors HAProxy through the agent and `scripts/haproxy_stats.py` (stats socket, no HTTP page needed): process metrics, LLD discovery of frontends/backends/servers, per-proxy items and down/5xx triggers. Written by hand, inspired by the official Zabbix HAProxy template (zabbix/zabbix, templates/app/haproxy_http) which uses the HTTP stats page instead. No code copied.

`templates/template_app_fluentd_by_http.yaml`: monitors Fluentd via its monitor_agent HTTP API. LLD discovers output plugins; per-plugin retry count, buffer queue length and queued size with retry/buffer triggers. `templates/template_app_opensearch_by_http.yaml`: monitors OpenSearch over the REST API: cluster status/shards, LLD node discovery with per-node JVM heap, RAM, CPU and heap/red/yellow triggers. Both written by hand against the public API docs; inspired by zabbix/community-templates and the official elasticsearch_http template, nothing copied.

`python3 scripts/validate_templates.py templates/*.yaml` checks template structure (UUIDs, key references, master items, trigger expressions) before importing. Tested here against saved HAProxy output in `tests/fixtures/`; not yet imported into a live Zabbix server.

## API toolkit
`scripts/zabbix_toolkit.py` automates day-to-day API work: bulk host registration from a CSV inventory (`import-hosts`), maintenance windows (`maintenance`), and a Markdown report of active problems (`problem-report`). Written by hand, inspired by the official zabbix/python-zabbix-utils library. Tested offline against `tests/mock_zabbix.py`, a mock JSON-RPC server that records every call (`python3 tests/test_toolkit.py`, 17 checks). Not yet run against a live Zabbix server.

## High-availability stack
`docker-compose.ha.yml` runs native Zabbix server HA (6.0+): two server nodes against one PostgreSQL (one active, one standby), the frontend learns the active node from the database, and the agent reports to both nodes so monitoring survives a failover. `docs/ha-notes.md` explains the design and gives a failover test plan. Written by hand, inspired by the official zabbix/zabbix-docker compose files. `python3 scripts/validate_compose.py docker-compose.yml:.env.example docker-compose.ha.yml:.env.ha.example` checks both stacks without Docker (25 checks). Not started here, no Docker in this environment; verify in your own lab with the steps in docs/ha-notes.md.

