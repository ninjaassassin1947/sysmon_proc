"""Pure-Python formatting helpers — no imports needed."""


def format_bytes(n: int | float | None) -> str:
    if n is None:
        return '--'
    n = float(n)
    for unit in ('B', 'KB', 'MB', 'GB', 'TB', 'PB'):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} EB"


def format_temperature(t: float | None) -> str:
    return '--' if t is None else f"{t:.0f} °C"


def format_frequency(mhz: float | None) -> str:
    if not mhz:
        return '--'
    if mhz >= 1000:
        return f"{mhz / 1000:.2f} GHz"
    return f"{mhz:.0f} MHz"


def format_speed(bps: float | None) -> str:
    return '--' if bps is None else format_bytes(bps) + '/s'
