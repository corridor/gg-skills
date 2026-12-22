import logging

import pytest

from ggskills import billing
from ggskills.config import Settings

M = 1_000_000


@pytest.mark.parametrize(
    ("model", "expected"),
    [("claude-sonnet-5-5", 12.2), ("gemini-4-hydrogen", 9.075), ("gemini-4-neon", 18.15), ("gpt-x", 4.1)],
)
def test_cost_from_input_cached_and_output_tokens(model, expected):
    settings = Settings(database_url="x", secret_key="s", codex_prices={"gpt-x": (1.0, 3.0)})
    spend = billing._priced(model, M, M, M, billing.prices(settings))
    assert spend.cost_usd == pytest.approx(expected)


def test_an_unknown_model_costs_the_highest_rate_and_is_warned_about_once(caplog):
    billing._WARNED.clear()
    with caplog.at_level(logging.WARNING, logger="ggskills.billing"):
        for _ in range(2):
            assert billing._priced("mystery-1", M, 0, M, billing.prices(None)).cost_usd == pytest.approx(24.0)
    assert sum("mystery-1" in r.getMessage() for r in caplog.records) == 1
