UV ?= uv
PYTHON = $(UV) run --locked python
CLI = $(PYTHON) -m delivery.cli
DB ?= .local/recheck-v2.sqlite3
SCENARIO ?= S1
PORT ?= 8765
CUTOFF = $(if $(AS_OF),--as-of "$(AS_OF)")
FORMAT = $(if $(JSON),--json)

.PHONY: seed scenarios run replay step review digest test check demo eval browser record
seed:
	@$(CLI) seed --db "$(DB)"

scenarios:
	@$(CLI) scenarios --db "$(DB)"

run replay:
	@$(CLI) replay "$(SCENARIO)" --db "$(DB)" $(CUTOFF) $(FORMAT)

step:
	@$(CLI) replay "$(SCENARIO)" --db "$(DB)" --step $(CUTOFF)

review:
	@$(CLI) review "$(SCENARIO)" --db "$(DB)" $(CUTOFF) $(FORMAT)

digest:
	@$(CLI) digest --db "$(DB)"

eval: seed
	@$(CLI) eval --db "$(DB)"

demo:
	@$(CLI) serve --db "$(DB)" --port "$(PORT)"

test:
	$(PYTHON) -m pytest -q

check: test
	$(UV) run --locked ruff check .
	$(UV) run --locked ruff format --check .

browser:
	$(UV) run --locked --group browser python -m scripts.browser

record:
	$(UV) run --locked --group browser python -m scripts.record
