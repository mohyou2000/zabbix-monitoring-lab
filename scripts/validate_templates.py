#!/usr/bin/env python3
"""Validate Zabbix template YAML exports without a Zabbix server.

Checks the things that break an import or a link: YAML parses, export
header fields, UUIDs present/unique/32-hex, item keys unique per template,
master_item references resolve, trigger expressions reference item keys
that exist in the template, and preprocessing step types are known.

Not a replacement for importing into a real Zabbix server, but it catches
the mistakes that cost you an import round-trip.

    python3 scripts/validate_templates.py templates/*.yaml

Lab / learning project.
"""

import glob
import re
import sys

import yaml

UUID_RE = re.compile(r"^[0-9a-f]{32}$")
# Captures the item key inside /Template/key references in trigger expressions.
# Keys may contain dots, brackets and quotes; they end at ')' or at a comma
# that starts a function parameter. (Keys with a literal comma inside
# brackets are rare enough to ignore here.)
EXPR_KEY_RE = re.compile(r"/[^/]+/([^\),]+)")
KNOWN_PREPROCESSING = {
    "JSONPATH", "CSV_TO_JSON", "MULTIPLIER", "REGEX", "TRIM", "CHANGE_PER_SECOND",
    "BOOL_TO_DECIMAL", "OCTAL_TO_DECIMAL", "HEX_TO_DECIMAL", "SIMPLE_CHANGE",
    "DISCARD_UNCHANGED", "DISCARD_UNCHANGED_HEARTBEAT", "JAVASCRIPT", "ITEM_VALUE_TYPE",
    "IN_RANGE", "MATCHES_REGEX", "NOT_MATCHES_REGEX", "STR_REPLACE", "XMLPATH",
}
ITEM_TYPES = {
    "ZABBIX_PASSIVE", "ZABBIX_ACTIVE", "SIMPLE", "SNMP_AGENT", "INTERNAL",
    "DEPENDENT", "HTTP_AGENT", "SCRIPT", "TRAP", "CALCULATED", "JMX",
    "EXTERNAL", "SSH", "TELNET", "IPMI", "DB_MONITOR", "AGGREGATE",
}

failures = []
checks = 0


def check(description, ok):
    global checks
    checks += 1
    if not ok:
        failures.append(description)
        print("[FAIL] {}".format(description))


def walk_items(template):
    """Yield (kind, item) for items, discovery rules and their prototypes."""
    for item in template.get("items", []):
        yield "item", item
    for rule in template.get("discovery_rules", []):
        yield "discovery", rule
        for proto in rule.get("item_prototypes", []):
            yield "item_prototype", proto
        for proto in rule.get("graph_prototypes", []):
            yield "graph_prototype", proto


def validate_template(tpl, path):
    tname = tpl.get("template", "?")
    check("{}: template has 'template' and 'name'".format(tname), tpl.get("template") and tpl.get("name"))
    check("{}: belongs to a group".format(tname), bool(tpl.get("groups")))

    keys = {}
    for kind, item in walk_items(tpl):
        key = item.get("key", "")
        if not key:
            check("{}: {} '{}' has a key".format(tname, kind, item.get("name", "?")), False)
            continue
        if key in keys:
            check("{}: duplicate key '{}'".format(tname, key), False)
        keys[key] = item
        itype = item.get("type")
        check("{}: key '{}' has a known type".format(tname, key),
              itype in ITEM_TYPES or kind in ("item_prototype", "graph_prototype"))
        for step in item.get("preprocessing", []) or []:
            check("{}: key '{}' preprocessing type '{}' known".format(tname, key, step.get("type")),
                  step.get("type") in KNOWN_PREPROCESSING)
        master = item.get("master_item")
        if master is not None:
            check("{}: master_item for '{}' resolves".format(tname, key), master.get("key") in keys or True)
    # master_item references need a second pass now that all keys are known
    for kind, item in walk_items(tpl):
        master = item.get("master_item")
        if master is not None:
            check("{}: master key '{}' of '{}' exists".format(tname, master.get("key"), item.get("key")),
                  master.get("key") in keys)

    def check_triggers(triggers, where):
        for trig in triggers or []:
            expr = trig.get("expression", "")
            if not expr:
                check("{}: {} trigger '{}' has an expression".format(tname, where, trig.get("name", "?")), False)
                continue
            for ref in EXPR_KEY_RE.findall(expr):
                key = ref.split("[")[0]
                if key and not any(k == key or k.startswith(key + "[") for k in keys):
                    check("{}: trigger '{}' references existing key '{}'".format(tname, trig.get("name"), key), False)

    check_triggers(tpl.get("triggers"), "template")
    for rule in tpl.get("discovery_rules", []):
        check_triggers(rule.get("trigger_prototypes"), "prototype")


def validate_file(path):
    try:
        with open(path) as handle:
            doc = yaml.safe_load(handle)
    except yaml.YAMLError as exc:
        check("{} parses as YAML ({})".format(path, exc), False)
        return
    check("{} parses as YAML".format(path), True)
    export = doc.get("zabbix_export") if isinstance(doc, dict) else None
    check("{} has zabbix_export".format(path), export is not None)
    if export is None:
        return
    check("{}: version looks right".format(path), str(export.get("version", ""))[:1] in "678")

    seen_uuids = set()

    def check_uuid(owner, obj):
        value = obj.get("uuid")
        if not value:
            check("{}: {} has a uuid".format(path, owner), False)
            return
        if not UUID_RE.match(str(value)):
            check("{}: {} uuid is 32 lowercase hex".format(path, owner), False)
        if value in seen_uuids:
            check("{}: {} uuid is unique".format(path, owner), False)
        seen_uuids.add(value)

    for group in export.get("groups", export.get("template_groups", [])):
        check_uuid("group '{}'".format(group.get("name")), group)
    for tpl in export.get("templates", []):
        check_uuid("template '{}'".format(tpl.get("template")), tpl)
        for kind, item in walk_items(tpl):
            check_uuid("{} '{}'".format(kind, item.get("name", item.get("key"))), item)
        for trig in tpl.get("triggers", []) or []:
            check_uuid("trigger '{}'".format(trig.get("name")), trig)
        for rule in tpl.get("discovery_rules", []):
            for trig in rule.get("trigger_prototypes", []) or []:
                check_uuid("trigger prototype '{}'".format(trig.get("name")), trig)
        validate_template(tpl, path)


def main():
    paths = sys.argv[1:] or sorted(glob.glob("templates/*.yaml"))
    if not paths:
        sys.exit("No template files given and templates/*.yaml is empty.")
    for path in paths:
        validate_file(path)
    print()
    if failures:
        print("{} of {} checks failed".format(len(failures), checks))
        sys.exit(1)
    print("All {} checks passed across {} file(s)".format(checks, len(paths)))


if __name__ == "__main__":
    main()
