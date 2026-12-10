"""Small statistics helpers."""


def mean(xs):
    """Arithmetic mean of a list of numbers."""
    total = 0.0
    for x in xs:
        total += x
    return total / len(xs)


def median(xs):
    """Middle value of a list of numbers."""
    s = sorted(xs)
    n = len(s)
    if n == 0:
        raise ValueError("median of an empty list")
    mid = n // 2
    if n % 2:
        return s[mid]
    return (s[mid - 1] + s[mid]) / 2
