"""Check the buyer's event-by-event replay at the terminal prompt."""

import pytest
from typer.testing import CliRunner

from delivery.cli import app


@pytest.fixture
def step(tmp_path):
    runner = CliRunner()
    db = str(tmp_path / "demo.sqlite3")
    seeded = runner.invoke(app, ["seed", "--db", db])
    assert seeded.exit_code == 0, seeded.output

    def run(keys, *options):
        return runner.invoke(app, ["replay", "S1", "--db", db, "--step", *options], input=keys)

    return run


def test_quitting_at_the_call_hides_the_credit(step):
    result = step("\n" * 4 + "q\n")
    assert result.exit_code == 0, result.output
    assert "CALL-001" in result.output
    assert "CM-0311" not in result.output
    assert "Price difference · €2,200.00" in result.output
    assert "credit" not in result.output.lower()


def test_five_advances_reveal_the_credit_without_an_extra_prompt(step):
    result = step("\n" * 5)
    assert result.exit_code == 0, result.output
    assert result.output.index("CALL-001") < result.output.index("CM-0311")
    assert "€2,200.00 credit" in result.output


def test_step_and_json_are_mutually_exclusive(step):
    result = step("", "--json")
    assert result.exit_code != 0
    assert "--step" in result.output and "--json" in result.output
