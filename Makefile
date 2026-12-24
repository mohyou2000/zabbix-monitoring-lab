# Demo stack shortcuts. `make demo` is the whole thing.
#
# Lab / learning project.

COMPOSE ?= docker compose -f docker-compose.demo.yml

.PHONY: demo seed down clean check urls

demo:
	$(COMPOSE) up -d --build
	$(COMPOSE) run --rm seed
	@$(MAKE) urls

seed:
	$(COMPOSE) run --rm seed

urls:
	@echo ""
	@echo "Zabbix frontend: http://localhost:8080  (Admin / zabbix)"
	@echo "Both are bound to 127.0.0.1 only: this stack is reachable from this machine, nothing else."
	@echo "Grafana:         http://localhost:3000  (opens on the demo dashboard read-only; admin / admin to edit)"
	@echo "The seed pushes one value above the template threshold, so a problem is open on purpose."

down:
	$(COMPOSE) down

clean:
	$(COMPOSE) down -v

check:
	python3 scripts/validate_compose.py
	python3 tests/test_validate_compose.py
	python3 scripts/validate_templates.py templates/*.yaml
	python3 tests/test_validate_templates.py
	python3 tests/test_toolkit.py
	python3 tests/test_noc_checks.py
	python3 tests/test_sender.py
	python3 tests/test_haproxy_stats.py
	python3 tests/test_demo.py
