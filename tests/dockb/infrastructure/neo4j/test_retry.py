"""Tests for retry_transient_errors."""

from unittest.mock import MagicMock, patch

import pytest
from neo4j.exceptions import ClientError, TransientError

from dockb.infrastructure.neo4j.retry import ATTEMPTS, retry_transient_errors


@pytest.fixture(autouse=True)
def pauses():
    with patch("dockb.infrastructure.neo4j.retry.time.sleep") as sleep:
        yield sleep


def test_returns_the_result_of_the_first_success(pauses: MagicMock) -> None:
    work = MagicMock(return_value="rows")
    assert retry_transient_errors(work) == "rows"
    work.assert_called_once_with()
    pauses.assert_not_called()


def test_repeats_the_work_after_a_transient_error(pauses: MagicMock) -> None:
    work = MagicMock(side_effect=[TransientError("deadlock"), TransientError("deadlock"), "rows"])
    assert retry_transient_errors(work) == "rows"
    assert work.call_count == 3
    assert pauses.call_count == 2
    assert all(0 < call.args[0] <= 1 for call in pauses.call_args_list)


def test_gives_up_with_the_last_error(pauses: MagicMock) -> None:
    errors = [TransientError(f"deadlock {number}") for number in range(ATTEMPTS)]
    work = MagicMock(side_effect=errors)
    with pytest.raises(TransientError) as raised:
        retry_transient_errors(work)
    assert raised.value is errors[-1]
    assert work.call_count == ATTEMPTS
    assert pauses.call_count == ATTEMPTS - 1


@pytest.mark.parametrize("error", [ClientError("constraint"), RuntimeError("bug"), ValueError("dirty")])
def test_does_not_repeat_after_any_other_error(error: Exception) -> None:
    work = MagicMock(side_effect=error)
    with pytest.raises(type(error)):
        retry_transient_errors(work)
    work.assert_called_once_with()
