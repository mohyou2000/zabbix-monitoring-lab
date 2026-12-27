# Demo stack shortcuts. `make demo` is the whole thing.
#
# Lab / learning project.

COMPOSE ?= docker compose -f docker-compose.demo.yml
# The 8.0 stack runs under its own project name so its database and Grafana
# volume never touch the 7.0 lab's, and on its own ports so both can run.
COMPOSE80 ?= docker compose -p zabbix80 -f docker-compose.8.0.yml

.PHONY: demo demo80 seed seed80 down down80 clean clean80 check urls urls80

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

demo80:
	$(COMPOSE80) up -d --build
	@$(MAKE) --no-print-directory seed80
	@$(MAKE) --no-print-directory urls80

# The template import is the step that breaks first on a newer Zabbix, so a
# failure here says so instead of ending on a bare "Error 1".
seed80:
	@$(COMPOSE80) run --rm seed || { \
		echo ""; \
		echo "The seed failed. On a newer Zabbix the template import is the first thing to look at:"; \
		echo "the templates here are exported in 6.0 format and the server converts them forward on import."; \
		echo "The seed printed the server's answer and the file above. The fix is one line in that export:"; \
		echo "set version: '<server version>' at the top of templates/*.yaml, then run make seed80 again."; \
		exit 1; \
	}

urls80:
	@echo ""
	@echo "Zabbix 8.0 frontend: http://localhost:8081  (Admin / zabbix)"
	@echo "Grafana 8.0 demo:    http://localhost:3001"
	@echo "Same lab as the 7.0 stack, on the version the exam runs. Its volumes are separate:"
	@echo "this stack never touches the 7.0 database."

down:
	$(COMPOSE) down

down80:
	$(COMPOSE80) down

clean80:
	$(COMPOSE80) down -v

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
