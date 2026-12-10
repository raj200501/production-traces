from calc import mean, median


def test_mean():
    assert mean([1, 2, 3]) == 2.0


def test_mean_empty():
    assert mean([]) == 0.0


def test_median():
    assert median([3, 1, 2]) == 2
