UV ?= uv
PYTHON = $(UV) run --locked python
CLI = $(PYTHON) -m delivery.cli
DB ?= .local/recheck.sqlite3
SCENARIO ?= S1

.PHONY: seed scenarios run replay step test check
seed:
	@$(CLI) seed --db "$(DB)"

scenarios:
	@$(CLI) scenarios --db "$(DB)"

run replay:
	@$(CLI) replay "$(SCENARIO)" --db "$(DB)" $(if $(AS_OF),--as-of "$(AS_OF)") $(if $(JSON),--json)

step:
	@$(CLI) replay "$(SCENARIO)" --db "$(DB)" --step

test:
	$(PYTHON) -m pytest -q

check: test
	$(UV) run --locked ruff check .
	$(UV) run --locked ruff format --check .
