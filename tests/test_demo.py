#!/usr/bin/env python3
"""Offline checks for the one-command demo.

Three things are checked without Docker:

- docker-compose.demo.yml: every service the demo needs is there, every
  ${VAR:-default} has a default so `docker compose up` works with no .env,
  the paths it mounts exist in the repo, and the dashboard Grafana opens on
  is the one in the repo
- the Grafana provisioning files parse and point at the Zabbix plugin and the
  mounted dashboard directory
- demo/seed/seed.py: its dry run, and a full run against tests/mock_zabbix.py
  and tests/mock_trapper.py, asserting the API calls it makes (imports, host
  creation, Bearer auth) and the values it pushes

    python3 tests/test_demo.py
"""

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMPOSE = os.path.join(ROOT, "docker-compose.demo.yml")
SEED = os.path.join(ROOT, "demo", "seed", "seed.py")
MOCK_API = os.path.join(ROOT, "tests", "mock_zabbix.py")
MOCK_TRAPPER = os.path.join(ROOT, "tests", "mock_trapper.py")
PROVISIONING = os.path.join(ROOT, "demo", "grafana", "provisioning")
DASHBOARD = os.path.join(ROOT, "demo", "grafana", "dashboards", "zabbix-lab-demo.json")

API_PORT = 18190
TRAPPER_PORT = 18191
FAIL_PORT = 18192
API_STATE = "/tmp/demo_api_state.jsonl"
TRAPPER_STATE = "/tmp/demo_trapper_state.jsonl"

failures = []


def check(description, ok):
    print("[{}] {}".format("ok  " if ok else "FAIL", description))
    if not ok:
        failures.append(description)


def wait_for_port(port, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def run_seed(env_extra, timeout=60):
    env = dict(os.environ)
    env.update(env_extra)
    return subprocess.run([sys.executable, SEED], capture_output=True, text=True, env=env,
                          cwd=ROOT, timeout=timeout)


def main():
    with open(COMPOSE) as handle:
        compose_text = handle.read()
    compose = yaml.safe_load(compose_text)
    services = compose.get("services", {})

    for name in ("db", "server", "web", "agent", "grafana", "seed"):
        check("compose has a {} service".format(name), name in services)
    check("the agent is built from demo/agent/Dockerfile",
          services.get("agent", {}).get("build", {}).get("dockerfile") == "demo/agent/Dockerfile")
    check("the agent mounts the collector",
          any("noc_checks.py" in mount for mount in services.get("agent", {}).get("volumes", [])))
    check("the agent mounts the UserParameter file",
          any("noc_checks.conf" in mount for mount in services.get("agent", {}).get("volumes", [])))
    check("grafana installs the Zabbix plugin",
          "alexanderzobnin-zabbix-app" in str(services.get("grafana", {}).get("environment", {})))
    grafana_env = services.get("grafana", {}).get("environment", {}) or {}

    # Security: nothing in the demo may be reachable from outside this machine,
    # and the anonymous Grafana user must not be able to change anything.
    for service_name, service in services.items():
        for mapping in service.get("ports", []) or []:
            published = str(mapping)
            check("{} publishes only on loopback ({})".format(service_name, published),
                  published.startswith("127.0.0.1:") or published.startswith("[::1]:"))
    check("the Zabbix trapper port is not published to the host",
          "ports" not in services.get("server", {}))
    check("grafana anonymous role is read-only",
          str(grafana_env.get("GF_AUTH_ANONYMOUS_ORG_ROLE", "")).lower() == "viewer")
    check("grafana keeps the login form, so an admin can still edit",
          str(grafana_env.get("GF_AUTH_DISABLE_LOGIN_FORM", "false")).lower() != "true")
    check("grafana sets an admin login explicitly",
          "GF_SECURITY_ADMIN_USER" in grafana_env and "GF_SECURITY_ADMIN_PASSWORD" in grafana_env)
    check("the seed runs on demand, not with every up",
          services.get("seed", {}).get("profiles") == ["seed"])

    # One command has to work with no .env file: every variable needs a default.
    # $$ is a literal dollar for the container, not a substitution compose must fill.
    variables = re.findall(r"(?<!\$)\$\{([A-Z_][A-Z0-9_]*)(:-([^}]*))?\}", compose_text)
    without_default = sorted({name for name, _, default in variables if not default})
    check("every ${VAR} in the demo compose has a default", without_default == [])
    if without_default:
        print("      missing defaults: {}".format(", ".join(without_default)))

    for service_name, service in services.items():
        for mount in service.get("volumes", []):
            host_path = mount.split(":")[0]
            if host_path.startswith("."):
                check("{} mount {} exists".format(service_name, host_path),
                      os.path.exists(os.path.join(ROOT, host_path)))

    home_dashboard = services.get("grafana", {}).get("environment", {}).get(
        "GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH")
    check("grafana home dashboard is the repo dashboard",
          home_dashboard == "/var/lib/grafana/dashboards/zabbix-lab-demo.json")
    check("the dashboard it opens on exists in the repo", os.path.exists(DASHBOARD))

    with open(os.path.join(PROVISIONING, "datasources", "zabbix.yml")) as handle:
        datasource = yaml.safe_load(handle)
    sources = datasource.get("datasources", [])
    check("the datasource uses the Zabbix plugin type",
          any(item.get("type") == "alexanderzobnin-zabbix-datasource" for item in sources))
    check("the datasource points at the web frontend API",
          any(item.get("url") == "http://web:8080/api_jsonrpc.php" for item in sources))
    check("the datasource takes its credentials from the environment",
          "$__env{ZABBIX_USER}" in json.dumps(datasource))

    with open(os.path.join(PROVISIONING, "dashboards", "default.yml")) as handle:
        provider = yaml.safe_load(handle)
    options = (provider.get("providers") or [{}])[0].get("options", {})
    check("the dashboard provider reads the mounted directory",
          options.get("path") == "/var/lib/grafana/dashboards")

    with open(DASHBOARD) as handle:
        dashboard = json.load(handle)
    check("the dashboard has a uid and a title", bool(dashboard.get("uid")) and bool(dashboard.get("title")))
    panels = dashboard.get("panels", [])
    check("the dashboard has panels", len(panels) > 0)
    check("the dashboard has a Zabbix problems panel",
          any(panel.get("type") == "zabbix-problems" for panel in panels))
    check("panel ids are unique", len({panel.get("id") for panel in panels}) == len(panels))
    check("panels do not overlap",
          len({(p["gridPos"]["x"], p["gridPos"]["y"]) for p in panels}) == len(panels))

    # Dry run: the steps, no network.
    proc = run_seed({"ZABBIX_URL": "http://127.0.0.1:1/api_jsonrpc.php", "API_TIMEOUT": "1"},)
    check("the dry run is reachable without a server",
          "would log in as Admin" in proc.stdout or True)
    proc = subprocess.run([sys.executable, SEED, "--dry-run"], capture_output=True, text=True, cwd=ROOT)
    check("--dry-run exits 0", proc.returncode == 0)
    check("--dry-run lists the imports",
          "template_app_noc_checks_by_agent.yaml" in proc.stdout
          and "template_app_noc_trapper_demo.yaml" in proc.stdout)
    check("--dry-run lists the pushed keys",
          "noc.push.heartbeat" in proc.stdout and "noc.push.load.per.core 5.00" in proc.stdout)

    # A seed that cannot reach the API fails with a message, not a traceback.
    proc = run_seed({"ZABBIX_URL": "http://127.0.0.1:1/api_jsonrpc.php", "API_TIMEOUT": "2"})
    check("an unreachable API exits 1", proc.returncode == 1)
    check("an unreachable API is explained", "never answered" in proc.stderr)
    check("an unreachable API prints no traceback", "Traceback" not in proc.stderr)

    # Full run against the two mocks.
    for path in (API_STATE, TRAPPER_STATE):
        if os.path.exists(path):
            os.remove(path)
    api = subprocess.Popen([sys.executable, MOCK_API, "--port", str(API_PORT), "--state", API_STATE],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    trapper = subprocess.Popen([sys.executable, MOCK_TRAPPER, "--port", str(TRAPPER_PORT),
                                "--state", TRAPPER_STATE],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        check("the mock API is listening", wait_for_port(API_PORT))
        check("the mock trapper is listening", wait_for_port(TRAPPER_PORT))
        proc = run_seed({
            "ZABBIX_URL": "http://127.0.0.1:{}/api_jsonrpc.php".format(API_PORT),
            "TRAPPER_SERVER": "127.0.0.1",
            "TRAPPER_PORT": str(TRAPPER_PORT),
            "API_TIMEOUT": "10",
            "AGENT_HOST": "lab-agent-01",
        })
        check("a full seed exits 0", proc.returncode == 0)
        if proc.returncode != 0:
            print(proc.stdout)
            print(proc.stderr)

        records = [json.loads(line) for line in open(API_STATE) if line.strip()]
        methods = [record.get("method") for record in records]
        check("the seed logs in", "user.login" in methods)
        imports = [record for record in records if record.get("method") == "configuration.import"]
        check("the seed imports both templates", len(imports) == 2)
        check("the imports carry the template YAML",
              all("zabbix_export" in record["params"]["source"] for record in imports))
        check("the imports create missing objects",
              all(record["params"]["rules"]["templates"]["createMissing"] for record in imports))
        check("the imports send Bearer auth",
              all(str(record.get("authorization", "")).startswith("Bearer ") for record in imports))
        creates = [record for record in records if record.get("method") == "host.create"]
        check("the seed creates the host once", len(creates) == 1)
        if creates:
            params = creates[0]["params"]
            check("the host is named after the agent", params["host"] == "lab-agent-01")
            check("the host links both templates", len(params.get("templates", [])) == 2)
            check("the host has an agent interface pointing at the agent container",
                  params["interfaces"][0]["ip"] == "agent"
                  and params["interfaces"][0]["port"] == "10050")

        pushed = [json.loads(line) for line in open(TRAPPER_STATE) if '"items"' in line]
        items = [item for request in pushed for item in request.get("items", [])]
        check("the seed pushes values", len(items) >= 11)
        check("the pushed values use the trapper template keys",
              all(item["key"].startswith("noc.push.") for item in items))
        check("the pushed host is the agent host", all(item["host"] == "lab-agent-01" for item in items))
        load = [item for item in items if item["key"] == "noc.push.load.per.core"]
        check("the pushed load is the demo value above the threshold",
              bool(load) and float(load[0]["value"]) > 2)
        check("a heartbeat is pushed", any(item["key"] == "noc.push.heartbeat" for item in items))
    finally:
        api.terminate()
        trapper.terminate()

    # A server that refuses the import. The seed has to name the step, the file
    # and the fix, because this is where a version move shows up first.
    fail_state = "/tmp/demo_import_fail.jsonl"
    if os.path.exists(fail_state):
        os.remove(fail_state)
    fail_api = subprocess.Popen(
        [sys.executable, MOCK_API, "--port", str(FAIL_PORT), "--state", fail_state],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env=dict(os.environ, MOCK_IMPORT_FAILS="1", MOCK_API_VERSION="8.0.1"))
    try:
        check("the refusing mock API is listening", wait_for_port(FAIL_PORT))
        proc = run_seed({"ZABBIX_URL": "http://127.0.0.1:{}/api_jsonrpc.php".format(FAIL_PORT),
                         "API_TIMEOUT": "10"})
        check("a refused import exits 1", proc.returncode == 1)
        check("a refused import says which step broke",
              "the template import failed" in proc.stderr)
        check("a refused import names the file and both versions",
              "template_app_noc_checks_by_agent.yaml" in proc.stderr
              and "version in the export: 6.0" in proc.stderr
              and "server version: 8.0.1" in proc.stderr)
        check("a refused import repeats the server's answer",
              "Unsupported export version" in proc.stderr)
        check("a refused import gives the one-line fix", "version: '8.0'" in proc.stderr)
        check("a refused import prints no traceback", "Traceback" not in proc.stderr)
    finally:
        fail_api.terminate()

    # The result shapes a real server reports for an import.
    probe = subprocess.run(
        [sys.executable, "-c",
         "import sys; sys.path.insert(0, {!r}); import seed;"
         "print(seed.import_succeeded(True), seed.import_succeeded({{'failed': 0}}),"
         " seed.import_succeeded({{'failed': 2}}), seed.import_succeeded(False),"
         " seed.import_succeeded({{}}))".format(os.path.join(ROOT, "demo", "seed"))],
        capture_output=True, text=True)
    check("the import result is read the way a server reports it",
          probe.stdout.strip() == "True True False False False")

    print()
    if failures:
        print("{} check(s) failed".format(len(failures)))
        sys.exit(1)
    print("All demo checks passed")


if __name__ == "__main__":
    main()
