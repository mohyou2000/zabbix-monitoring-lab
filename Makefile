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
	@echo "Grafana:         http://localhost:3000  (anonymous admin, opens on the demo dashboard)"
	@echo "The seed pushes one value above the template threshold, so a problem is open on purpose."

down:
	$(COMPOSE) down

clean:
	$(COMPOSE) down -v

check:
	python3 scripts/validate_compose.py docker-compose.yml:.env.example docker-compose.ha.yml:.env.ha.example
	python3 scripts/validate_templates.py templates/*.yaml
	python3 tests/test_toolkit.py
	python3 tests/test_noc_checks.py
	python3 tests/test_sender.py
	python3 tests/test_demo.py
