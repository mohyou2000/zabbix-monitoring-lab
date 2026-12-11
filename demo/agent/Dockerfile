# Agent 2 for the demo stack: the stock image plus python3, so the
# UserParameters in scripts/noc_checks.conf can run inside the container.
#
#   docker compose -f docker-compose.demo.yml build agent
#
# Lab / learning project.

FROM zabbix/zabbix-agent2:alpine-7.0-latest

USER root
RUN apk add --no-cache python3

# The collector and its config are mounted from the repo at run time, not
# baked in, so the container always runs the scripts in the checkout.
USER zabbix
