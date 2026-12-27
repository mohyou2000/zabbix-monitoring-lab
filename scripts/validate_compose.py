#!/usr/bin/env python3
"""Sanity-check docker-compose files without Docker.

For each compose file: YAML parses, service names and depends_on references
resolve, published host ports are unique, every published port is bound to
127.0.0.1, and every ${VAR} without a default is documented in the matching env
example file.

With no arguments it checks every docker-compose*.yml in the repo, pairing
docker-compose.ha.yml with .env.ha.example and everything else with
.env.example. Arguments still work when you want one file:

    python3 scripts/validate_compose.py docker-compose.yml:.env.example

Lab / learning project.
"""

import glob
import os
import re
import sys

import yaml

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VAR_RE = re.compile(r"\$\{([A-Z0-9_]+)(:-[^}]*)?\}")
failures = []
checks = 0


def check(description, ok):
    global checks
    checks += 1
    status = "ok  " if ok else "FAIL"
    print("[{}] {}".format(status, description))
    if not ok:
        failures.append(description)


def parse_port(mapping):
    """(host_ip, host_port, protocol) for one compose port mapping."""
    text = str(mapping).strip().strip('"').strip("'")
    protocol = "tcp"
    if "/" in text:
        text, protocol = text.rsplit("/", 1)
    parts = text.split(":")
    if len(parts) == 1:
        return None, parts[0], protocol          # container port only
    if len(parts) == 2:
        return None, parts[0], protocol          # host:container
    return ":".join(parts[:-2]), parts[-2], protocol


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
        check("{}: service '{}' has an image or a build".format(compose_path, name),
              bool(svc.get("image") or svc.get("build")))
        deps = svc.get("depends_on", [])
        dep_names = deps.keys() if isinstance(deps, dict) else deps
        for dep in dep_names:
            check("{}: '{}' depends_on '{}' exists".format(compose_path, name, dep),
                  dep in services)

    ports = []
    for name, svc in services.items():
        for mapping in svc.get("ports", []) or []:
            host_ip, host_port, protocol = parse_port(mapping)
            ports.append((host_ip, host_port, protocol, name))
    seen = {}
    for host_ip, host_port, protocol, name in ports:
        key = "{}:{}/{}".format(host_ip or "*", host_port, protocol)
        if key in seen:
            check("{}: host port {} used twice ({} and {})".format(compose_path, key, seen[key], name), False)
        seen[key] = name
    check("{}: {} published host port(s) unique".format(compose_path, len(ports)), True)

    # The lab is meant to answer on this machine only: anything else is a
    # deliberate decision, so it has to fail here first.
    for host_ip, host_port, protocol, name in ports:
        check(
            "{}: '{}' publishes {}/{} on 127.0.0.1".format(compose_path, name, host_port, protocol),
            host_ip == "127.0.0.1",
        )

    try:
        with open(env_path) as handle:
            env_vars = {line.split("=", 1)[0].strip() for line in handle if "=" in line and not line.startswith("#")}
    except OSError:
        env_vars = set()
        check("{}: env example '{}' exists".format(compose_path, env_path), False)
    for var, default in sorted(set(VAR_RE.findall(raw))):
        if default:
            continue          # has a fallback in the file, nothing to document
        check("{}: ${{{}}} documented in {}".format(compose_path, var, env_path), var in env_vars)

    # Zabbix image conventions, regression checks for past mistakes: verified
    # against zabbix-docker templates/entrypoints/ on branches 7.0 and 8.0.
    for name, svc in services.items():
        image = str(svc.get("image", ""))
        env = svc.get("environment", []) or []
        if isinstance(env, list):
            env = dict(e.split("=", 1) if "=" in e else (e, "") for e in env)
        if "zabbix-web" in image:
            check("{}: web '{}' leaves ZBX_SERVER_HOST unset "
                  "(the frontend reads the server address from the DB, "
                  "the entrypoint does not use this variable)"
                  .format(compose_path, name),
                  "ZBX_SERVER_HOST" not in env)
        if "zabbix-agent2" in image:
            check("{}: agent2 '{}' does not use ZBX_SERVER_ACTIVE "
                  "(the entrypoint reads ZBX_ACTIVESERVERS instead; checked on 7.0 and 8.0)"
                  .format(compose_path, name),
                  "ZBX_SERVER_ACTIVE" not in env)
            active = str(env.get("ZBX_ACTIVESERVERS", ""))
            if active:
                check("{}: agent2 '{}' ZBX_ACTIVESERVERS is semicolon-separated "
                      "(HA pair syntax for ServerActive)".format(compose_path, name),
                      "," not in active)


def default_pairs():
    """Every compose file in the repo, with the env example it belongs to."""
    pairs = []
    for path in sorted(glob.glob(os.path.join(REPO_ROOT, "docker-compose*.yml"))):
        name = os.path.basename(path)
        env_example = ".env.ha.example" if ".ha." in name else ".env.example"
        pairs.append("{}:{}".format(name, env_example))
    return pairs


def main():
    pairs = sys.argv[1:] or default_pairs()
    if not pairs:
        sys.exit("no docker-compose*.yml found")
    for pair in pairs:
        compose_path, _, env_path = pair.partition(":")
        validate(compose_path, env_path or ".env.example")
    print()
    if failures:
        print("{} of {} checks failed".format(len(failures), checks))
        sys.exit(1)
    print("All {} checks passed".format(checks))


if __name__ == "__main__":
    main()
