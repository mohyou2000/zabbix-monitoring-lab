# The one-command demo

```bash
make demo
```

That builds the agent image, starts the stack, runs the seed job and prints the URLs. `make down` stops it, `make clean` also removes the volumes (a fresh database next time).

## What comes up

| Service | What it is |
| --- | --- |
| `db` | PostgreSQL 16, the Zabbix database |
| `server` | `zabbix/zabbix-server-pgsql:alpine-7.0-latest` |
| `web` | `zabbix/zabbix-web-nginx-pgsql:alpine-7.0-latest`, http://localhost:8080 |
| `agent` | agent 2 with `python3` added, running this repo's `scripts/noc_checks.py` through `scripts/noc_checks.conf` |
| `grafana` | Grafana with the Zabbix plugin, datasource and dashboard provisioned from `demo/grafana/`, http://localhost:3000 |
| `seed` | one-shot job: imports the templates, creates the host, pushes values, then exits |

Nothing in the stack is clicked through: the datasource, the dashboard, the templates and the host all come from files or the seed job. Grafana serves the demo dashboard read-only to anyone on this machine; editing it needs the admin login below.

## What the seed does

`demo/seed/seed.py`, run by `make demo` (or `make seed` on its own):

1. waits for the API to answer, then logs in (`Admin` / `zabbix` by default, `ZABBIX_USER` and `ZABBIX_PASSWORD` override)
2. imports `templates/template_app_noc_checks_by_agent.yaml` and `templates/template_app_noc_trapper_demo.yaml` with create-and-update rules
3. creates the host `lab-agent-01` with both templates and an agent interface pointing at the `agent` container, so the passive checks start collecting
4. runs `scripts/noc_checks.py trapper` and pushes the result with `scripts/zabbix_sender.py`

One value is set on purpose: the pushed load per core is `5.00`, above the trapper template's threshold of 2, so the demo has a real open problem instead of an empty screen. Everything else the seed pushes is what the collector read from its own container. `DEMO_LOAD_VALUE` changes it.

`python3 demo/seed/seed.py --dry-run` prints every call it would make and changes nothing.

## Where to look

- **Grafana** http://localhost:3000 - the "Zabbix lab demo" dashboard: active problems, and a text panel with these notes
- **Zabbix** http://localhost:8080 - *Monitoring > Problems* for the open trigger, *Monitoring > Latest data* filtered on `lab-agent-01` for the passive items (`noc.load.per.core`, `noc.process.zombies`, the socket counts) and the trapper items (`noc.push.*`)
- **Agent container**: `docker compose -f docker-compose.demo.yml exec agent python3 /etc/zabbix/scripts/noc_checks.py all` shows the same numbers the agent reports

## Requirements and knobs

- Docker with the compose plugin (v2). The first run pulls images and the Grafana plugin, so it needs internet.
- Ports 8080 (Zabbix) and 3000 (Grafana) must be free on the host. Both are bound to 127.0.0.1. The Zabbix trapper port 10051 is not published at all: the seed pushes from inside the compose network.
- Every variable in `docker-compose.demo.yml` has a lab default, so no `.env` file is needed. `POSTGRES_PASSWORD`, `AGENT_HOST`, `ZABBIX_USER`, `ZABBIX_PASSWORD`, `DEMO_LOAD_VALUE` and `PHP_TZ` are the ones worth changing.

## Security: this stack is local only

- Every published port is bound to `127.0.0.1`, so the frontend and the dashboard are reachable from this machine and nowhere else. Do not widen those bindings on a machine that shares a network with anything you do not trust, and do not port-forward them.
- Grafana allows anonymous access as **Viewer**: anyone who opens http://localhost:3000 sees the dashboard and cannot change it. Editing needs the admin login, `admin` / `admin` by default, overridable with `GRAFANA_ADMIN_USER` and `GRAFANA_ADMIN_PASSWORD`.
- The Zabbix frontend keeps its documented login, `Admin` / `zabbix`, which is the Zabbix default. Change it before the stack is reachable by anything other than you.
- The trapper port is not published, and the seed runs inside the compose network, so nothing outside needs port 10051.
- Grafana installs the Zabbix plugin from grafana.com at startup, so the containers need outbound internet on the first run.

`tests/test_demo.py` fails if a published port is not loopback, if Grafana's anonymous role is anything but Viewer, if the Grafana login form is disabled, or if the trapper port is published, so the demo cannot quietly reopen any of this.

## What can go wrong

- The demo uses the Zabbix default login (`Admin` / `zabbix`). If your frontend is set to force a password change, change it in the UI and export `ZABBIX_PASSWORD` before `make demo`.
- The dashboard panels are Grafana-Zabbix plugin panel types (`zabbix-problems`). Grafana installs the plugin at startup from grafana.com; a panel type the installed plugin version does not know renders as a plugin error in that panel only, and the rest of the dashboard still works.
- If the seed runs before the frontend is ready, it retries until `API_TIMEOUT` (180 seconds by default) and then exits non-zero with the reason. `make seed` re-runs it.

## Offline checks

```bash
python3 tests/test_demo.py
```

53 checks with no Docker: the compose file has every service, every `${VAR}` has a default, mounted paths exist, the provisioning files point at the Zabbix plugin and the mounted dashboard directory, the dashboard JSON parses and its panels do not overlap, every published port is loopback only, Grafana's anonymous role is Viewer with the login form kept, the trapper port is not published, the seed's dry run prints the right steps, an unreachable API exits 1 with a message, and a full seed against `tests/mock_zabbix.py` and `tests/mock_trapper.py` makes the expected API calls (both imports, Bearer auth, one `host.create` with both templates) and pushes the expected values.

What those checks cannot tell you is whether the containers actually come up and the panels render. That needs a Docker host.

Lab / learning project.
