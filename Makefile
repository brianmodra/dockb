include .env
export

all: sort check_static_typing detect_cycles lint test
	@$(MAKE) --no-print-directory security_if_due

sort:
	ruff check --fix --select I src tests

check_static_typing:
	mypy src --check-untyped-defs

lint:
	pylint src && pylint --rcfile=tests/pylintrc tests
	black src tests
	ruff check --fix src tests

detect_cycles:
	cd src/dockb; pycycle --here

test:
	pytest --ignore=tests/integration

test_integration:
	if [ -f .env ]; then set -a; . ./.env; set +a; fi; pytest tests/integration -v -s

run:
	@bash scripts/run.sh

migrate:
	neo4j-migrations --location=file:$(CURDIR)/neo4j/migrations --address=$(NEO4J_URL) \
		--username=$(NEO4J_USER) --password:env=NEO4J_PASSWORD \
		--database=$(NEO4J_DATABASE) migrate

# Third-party scanners get a clean environment, because `export` above would hand them the secrets in .env.
CLEAN_ENV = env -i PATH="$(PATH)" HOME="$(HOME)"
GITLEAKS_IMAGE = ghcr.io/gitleaks/gitleaks:v8.30.1

# Holds the time of the last scan that found nothing. A scan with findings is not recorded, so that it is repeated until they are dealt with.
LAST_CLEAN_SCAN = $(CURDIR)/.last_clean_security_scan

security: audit_python audit_npm scan_source scan_secret_history scan_secret_files
	@date > $(LAST_CLEAN_SCAN)

security_if_due:
	@if [ -n "$$(find $(LAST_CLEAN_SCAN) -mtime -7 2>/dev/null)" ]; then \
		echo "The last clean security scan is less than a week old."; \
	else \
		$(MAKE) --no-print-directory --output-sync=target -j4 -k security; \
	fi

audit_python:
	$(CLEAN_ENV) uvx pip-audit@2.10.1 --path $(CURDIR)/.venv/lib/python3*/site-packages

audit_npm:
	$(CLEAN_ENV) npm --prefix $(CURDIR)/frontend audit --audit-level=high

scan_source:
	$(CLEAN_ENV) uvx bandit@1.9.4 -q -r $(CURDIR)/src -ll

scan_secret_history:
	$(CLEAN_ENV) docker run --rm --network none -v $(CURDIR)/.git:/repo/.git:ro \
		-v $(CURDIR)/.gitleaksignore:/repo/.gitleaksignore:ro \
		-e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0='*' \
		$(GITLEAKS_IMAGE) git /repo --gitleaks-ignore-path /repo/.gitleaksignore --redact --verbose --no-banner

# The history scan cannot see uncommitted work. Ignored files stay out, so .env never enters the container.
scan_secret_files:
	git -C $(CURDIR) ls-files -z --cached --others --exclude-standard \
		| tar -C $(CURDIR) --null --ignore-failed-read -T - -cf - \
		| $(CLEAN_ENV) docker run --rm -i --network none --entrypoint sh $(GITLEAKS_IMAGE) \
			-c 'mkdir /tmp/scan && tar -xf - -C /tmp/scan && gitleaks dir /tmp/scan --redact --verbose --no-banner'

.PHONY: all check_static_typing lint detect_cycles sort run test test_integration migrate \
	security security_if_due audit_python audit_npm scan_source scan_secret_history scan_secret_files
