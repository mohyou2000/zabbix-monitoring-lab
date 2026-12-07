#!/usr/bin/env python3
"""Sanity-check docker-compose files without Docker.

For each compose file given: YAML parses, service names and depends_on
references resolve, published host ports are unique, and every ${VAR}
referenced in the file exists in the matching env example file.

    python3 scripts/validate_compose.py docker-compose.yml:.env.example docker-compose.ha.yml:.env.ha.example

Lab / learning project.
"""

import re
import sys

import yaml

VAR_RE = re.compile(r"\$\{([A-Z0-9_]+)(?::-[^}]*)?\}")
failures = []
checks = 0


def check(description, ok):
    global checks
    checks += 1
    status = "ok  " if ok else "FAIL"
    print("[{}] {}".format(status, description))
    if not ok:
        failures.append(description)


def validate(compose_path, env_path):
    try:
        with open(compose_path) as handle:
            raw = handle.read()
        doc = yaml.safe_load(raw)
    except (OSError, yaml.YAMLError) as exc:
        check("{} parses ({})".format(compose_path, exc), False)
        return
    check("{} parses as YAML".format(compose_path), True)

    services = doc.get("services", {})
    check("{}: has services".format(compose_path), len(services) > 0)

    for name, svc in services.items():
        check("{}: service '{}' has an image".format(compose_path, name), bool(svc.get("image")))
        deps = svc.get("depends_on", [])
        dep_names = deps.keys() if isinstance(deps, dict) else deps
        for dep in dep_names:
            check("{}: '{}' depends_on '{}' exists".format(compose_path, name, dep),
                  dep in services)

    ports = []
    for name, svc in services.items():
        for mapping in svc.get("ports", []) or []:
            host_port = str(mapping).split(":")[0].strip('"')
            ports.append((host_port, name))
    seen = {}
    for port, name in ports:
        if port in seen:
            check("{}: host port {} used twice ({} and {})".format(compose_path, port, seen[port], name), False)
        seen[port] = name
    check("{}: {} published host port(s) unique".format(compose_path, len(ports)), True)

    try:
        with open(env_path) as handle:
            env_vars = {line.split("=", 1)[0].strip() for line in handle if "=" in line and not line.startswith("#")}
    except OSError:
        env_vars = set()
        check("{}: env example '{}' exists".format(compose_path, env_path), False)
    for var in sorted(VAR_RE.findall(raw)):
        check("{}: ${{{}}} documented in {}".format(compose_path, var, env_path), var in env_vars)

    # Zabbix 7.0 image conventions, regression checks for past mistakes:
    # verified against zabbix-docker branch 7.0, templates/entrypoints/.
    for name, svc in services.items():
        image = str(svc.get("image", ""))
        env = svc.get("environment", []) or []
        if isinstance(env, list):
            env = dict(e.split("=", 1) if "=" in e else (e, "") for e in env)
        if "zabbix-web" in image:
            check("{}: web '{}' leaves ZBX_SERVER_HOST unset "
                  "(7.0 frontend autodiscovers the active HA node from the DB)"
                  .format(compose_path, name),
                  "ZBX_SERVER_HOST" not in env)
        if "zabbix-agent2" in image:
            check("{}: agent2 '{}' does not use ZBX_SERVER_ACTIVE "
                  "(ignored by the 7.0 entrypoint, use ZBX_ACTIVESERVERS)"
                  .format(compose_path, name),
                  "ZBX_SERVER_ACTIVE" not in env)
            active = str(env.get("ZBX_ACTIVESERVERS", ""))
            if active:
                check("{}: agent2 '{}' ZBX_ACTIVESERVERS is semicolon-separated "
                      "(HA pair syntax for ServerActive)".format(compose_path, name),
                      "," not in active)


def main():
    if len(sys.argv) < 2:
        sys.exit("usage: validate_compose.py COMPOSE:ENV_EXAMPLE [...]")
    for pair in sys.argv[1:]:
        compose_path, _, env_path = pair.partition(":")
        validate(compose_path, env_path or ".env.example")
    print()
    if failures:
        print("{} of {} checks failed".format(len(failures), checks))
        sys.exit(1)
    print("All {} checks passed".format(checks))


if __name__ == "__main__":
    main()
