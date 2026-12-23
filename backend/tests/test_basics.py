import pytest
from hypothesis import given
from hypothesis import strategies as st

from milao.matching.calibrate import choose_threshold, upper_bound
from milao.matching.similarity import trx_similarity
from milao.money import fee_for, format_taka, parse_taka


@pytest.mark.parametrize(
    ("text", "paisa"),
    [("1250", 125000), ("1,25,000.50", 12500050), ("৳ ১২৫০.৭৫", 125075), ("-60", -6000)],
)
def test_amounts_are_read(text, paisa):
    assert parse_taka(text) == paisa


@pytest.mark.parametrize("text", ["", "abc", "1.005", "NaN", "Infinity", "1e99"])
def test_bad_amounts_are_refused(text):
    with pytest.raises(ValueError):
        parse_taka(text)


@given(st.integers(-(10**13), 10**13))
def test_amounts_survive_a_round_trip(paisa):
    assert parse_taka(format_taka(paisa)) == paisa


def test_amounts_are_grouped_in_lakhs():
    assert format_taka(1234567890) == "1,23,45,678.90"


def test_fees_round_half_up():
    assert fee_for(131000, 180) == 2358
    assert fee_for(25, 200) == 1  # 0.5 paisa


def test_lookalike_mistakes_cost_less_than_random_ones():
    real = "8N0QK2LM4X"
    assert trx_similarity(real, real) == 1
    assert trx_similarity("8NOQK2LM4X", real) > trx_similarity("8NHQK2LM4X", real)
    assert trx_similarity("N80QK2LM4X", real) >= 0.9  # two characters swapped
    assert 0.5 < trx_similarity("2LM4X", real) < 1  # only the end was sent
    assert trx_similarity("ZZZZZZZZZZ", real) < 0.2


@given(st.text("ABC018OI", max_size=10), st.text("ABC018OI", min_size=1, max_size=10))
def test_similarity_stays_between_zero_and_one(typed, real):
    assert 0 <= trx_similarity(typed, real) <= 1


def test_error_bound_matches_the_known_formula():
    # With no errors the bound solves (1 - p)^n = 0.05.
    assert upper_bound(0, 1000) == pytest.approx(1 - 0.05 ** (1 / 1000))
    assert upper_bound(0, 0) == 1


def test_threshold_accepts_nothing_without_enough_proof():
    assert choose_threshold([(0.99, True)] * 100, target=0.001)[0] > 1


def test_threshold_stops_before_the_errors():
    good, bad = [(0.99, True)] * 5000, [(0.6, False)] * 100
    threshold, meta = choose_threshold(good + bad, target=0.001)
    assert 0.6 < threshold <= 0.99
    assert meta["errors"] == 0


def test_easy_matches_cannot_hide_bad_guesses():
    easy, guesses = [(0.99, True)] * 100_000, [(0.5, True), (0.5, False)] * 10
    threshold, meta = choose_threshold(easy + guesses * 2, target=0.001)
    assert threshold > 0.5 and meta["errors"] == 0
