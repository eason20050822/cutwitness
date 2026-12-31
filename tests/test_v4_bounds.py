from cutwitness.cost_bounds import bounds


def test_failure_cost_does_not_discard_nonpositive_draws():
    draws = [(2, 6, 2, 3000)] * 4500 + [(0, 1, 5, 5000)] * 500
    assert bounds(draws) == dict(
        input_per_net=[3, None],
        output_per_net=[1, None],
        total_per_net=[4, None],
        ms_per_net=[1.5, None],
    )
    assert bounds([(-1, 3, 4, 2000)] * 5000)["total_per_net"] == [None, None]
