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
