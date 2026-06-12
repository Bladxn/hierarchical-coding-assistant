from buggy_calc import mean, total


def test_mean_of_known_values():
    assert mean([2, 4, 6]) == 4


def test_total():
    assert total([1, 2, 3]) == 6
