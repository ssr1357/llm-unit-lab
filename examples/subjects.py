"""Small documented targets for reproducible experiments."""


def clamp(value: int, lower: int, upper: int) -> int:
    """Return lower if value < lower; upper if value > upper; otherwise value.
    Raise ValueError if lower > upper.
    """
    if lower > upper:
        raise ValueError("lower exceeds upper")
    if value < lower:
        return lower
    if value > upper:
        return upper
    return value


def normalize_name(text: str) -> str:
    """Strip outer whitespace and convert to lowercase. Reject blank names with ValueError."""
    result = text.strip().lower()
    if not result:
        raise ValueError("blank name")
    return result


def unique_even(values: list[int]) -> list[int]:
    """Return even integers once each, preserving first occurrence order."""
    result = []
    for value in values:
        if value % 2 == 0 and value not in result:
            result.append(value)
    return result


def buggy_absolute(value: int) -> int:
    """Return the nonnegative absolute value of the input."""
    # Intentionally buggy, to demonstrate that assertions are preserved.
    return value
