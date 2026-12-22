import pytest

from repo_investigator.budget import Budget
from repo_investigator.errors import BudgetExceeded


def test_call_cap_stops_the_run():
    budget = Budget(max_calls=1)
    budget.reserve()
    budget.charge(100)
    with pytest.raises(BudgetExceeded):
        budget.reserve()


def test_token_cap_stops_the_run():
    budget = Budget(max_calls=10, max_input_tokens=150)
    budget.charge(100)
    with pytest.raises(BudgetExceeded):
        budget.charge(100)


def test_round_trips_through_a_dict():
    budget = Budget(max_calls=5, used_calls=2, used_input_tokens=900)
    assert Budget.from_dict(budget.to_dict()) == budget
