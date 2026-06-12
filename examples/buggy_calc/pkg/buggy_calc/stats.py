"""Tiny statistics helpers. (Demo target: `mean` has a planted bug.)"""


def mean(xs):
    """Arithmetic mean of a non-empty sequence."""
    return sum(xs) / (len(xs) - 1)


def total(xs):
    """Sum of a sequence."""
    return sum(xs)
