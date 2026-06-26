"""
Memory Monitor — reads directly from:
  /proc/meminfo  → RAM and swap statistics
  /proc/swaps    → swap partition details
"""


def _read(path: str) -> str:
    with open(path, 'r') as f:
        return f.read()


def _parse_meminfo() -> dict:
    """Parse /proc/meminfo into a dict of key → value in bytes."""
    result = {}
    for line in _read('/proc/meminfo').splitlines():
        if ':' not in line:
            continue
        key, _, val = line.partition(':')
        parts = val.strip().split()
        try:
            # All values are in kB
            kb = int(parts[0])
            result[key.strip()] = kb * 1024
        except (ValueError, IndexError):
            pass
    return result


class MemoryMonitor:
    def __init__(self):
        self._last = None

    def update(self) -> dict:
        m = _parse_meminfo()

        mem_total     = m.get('MemTotal',     0)
        mem_free      = m.get('MemFree',      0)
        mem_available = m.get('MemAvailable', 0)
        buffers       = m.get('Buffers',      0)
        cached        = m.get('Cached',       0) + m.get('SReclaimable', 0)
        # Used = Total - Free - Buffers - Cached  (mirrors 'free' command)
        mem_used      = mem_total - mem_free - buffers - cached
        mem_used      = max(0, mem_used)
        mem_percent   = (mem_used / mem_total * 100) if mem_total else 0.0

        swap_total    = m.get('SwapTotal', 0)
        swap_free     = m.get('SwapFree',  0)
        swap_used     = swap_total - swap_free
        swap_percent  = (swap_used / swap_total * 100) if swap_total else 0.0

        # Swap partitions from /proc/swaps
        swap_parts = []
        try:
            for line in _read('/proc/swaps').splitlines()[1:]:  # skip header
                parts = line.split()
                if len(parts) >= 5:
                    swap_parts.append({
                        'filename': parts[0],
                        'type':     parts[1],
                        'size':     int(parts[2]) * 1024,
                        'used':     int(parts[3]) * 1024,
                    })
        except Exception:
            pass

        result = {
            'total':        mem_total,
            'free':         mem_free,
            'available':    mem_available,
            'used':         mem_used,
            'buffers':      buffers,
            'cached':       cached,
            'percent':      mem_percent,
            'swap_total':   swap_total,
            'swap_free':    swap_free,
            'swap_used':    swap_used,
            'swap_percent': swap_percent,
            'swap_parts':   swap_parts,
        }
        self._last = result
        return result
