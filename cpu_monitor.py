
import time
import os


def _read(path: str) -> str:
    with open(path, 'r') as f:
        return f.read()


def _parse_stat_line(line: str) -> dict:
    """Parse a single 'cpu...' line from /proc/stat.
    Fields: user nice system idle iowait irq softirq steal guest guest_nice
    """
    parts = line.split()
    name = parts[0]
    vals = list(map(int, parts[1:]))
    # Pad to 10 fields
    while len(vals) < 10:
        vals.append(0)
    return {
        'name':       name,
        'user':       vals[0],
        'nice':       vals[1],
        'system':     vals[2],
        'idle':       vals[3],
        'iowait':     vals[4],
        'irq':        vals[5],
        'softirq':    vals[6],
        'steal':      vals[7],
        'guest':      vals[8],
        'guest_nice': vals[9],
    }


def _cpu_pct(prev: dict, curr: dict) -> float:
    """Compute CPU usage % between two /proc/stat snapshots."""
    prev_idle = prev['idle'] + prev['iowait']
    curr_idle = curr['idle'] + curr['iowait']

    prev_total = sum(v for k, v in prev.items() if k != 'name')
    curr_total = sum(v for k, v in curr.items() if k != 'name')

    d_idle  = curr_idle  - prev_idle
    d_total = curr_total - prev_total

    if d_total == 0:
        return 0.0
    return max(0.0, min(100.0, (1.0 - d_idle / d_total) * 100.0))


def _read_stat() -> dict:
    """Return dict of cpu-name → parsed stat dict."""
    result = {}
    for line in _read('/proc/stat').splitlines():
        if line.startswith('cpu'):
            parsed = _parse_stat_line(line)
            result[parsed['name']] = parsed
    return result


def _read_cpuinfo() -> dict:
    """Parse /proc/cpuinfo → model name, MHz, physical/logical counts."""
    model = 'Unknown'
    mhz   = 0.0
    logical = 0
    physical_ids = set()
    core_ids     = set()

    current_phys = None
    current_core = None

    for line in _read('/proc/cpuinfo').splitlines():
        if ':' not in line:
            continue
        key, _, val = line.partition(':')
        key = key.strip()
        val = val.strip()

        if key == 'model name' and model == 'Unknown':
            model = val
        elif key == 'cpu MHz':
            try:
                mhz = float(val)
            except ValueError:
                pass
        elif key == 'processor':
            logical += 1
        elif key == 'physical id':
            current_phys = val
            physical_ids.add(val)
        elif key == 'core id':
            current_core = val
            if current_phys is not None:
                core_ids.add((current_phys, current_core))

    physical = len(core_ids) if core_ids else max(1, len(physical_ids))
    if physical == 0:
        physical = 1
    if logical == 0:
        logical = 1

    return {'model': model, 'mhz': mhz,
            'logical': logical, 'physical': physical}


def _read_uptime() -> str:
    """Parse /proc/uptime → human-readable string."""
    raw = _read('/proc/uptime').split()[0]
    total_sec = int(float(raw))
    days,  rem  = divmod(total_sec, 86400)
    hours, rem  = divmod(rem, 3600)
    mins,  secs = divmod(rem, 60)
    if days:
        return f"{days}d {hours}h {mins}m"
    return f"{hours}h {mins}m {secs}s"


def _read_loadavg() -> tuple:
    """Parse /proc/loadavg → (1m, 5m, 15m) floats."""
    parts = _read('/proc/loadavg').split()
    return (float(parts[0]), float(parts[1]), float(parts[2]))


def _read_temperature() -> float | None:
    """Try to read CPU temp from /sys/class/thermal."""
    base = '/sys/class/thermal'
    if not os.path.isdir(base):
        return None
    for zone in sorted(os.listdir(base)):
        zone_path = os.path.join(base, zone)
        type_path = os.path.join(zone_path, 'type')
        temp_path = os.path.join(zone_path, 'temp')
        try:
            zone_type = open(type_path).read().strip().lower()
            if any(t in zone_type for t in ('cpu', 'x86', 'core', 'acpi', 'k10')):
                raw = int(open(temp_path).read().strip())
                return raw / 1000.0
        except Exception:
            continue
    # Fallback: return first available zone
    for zone in sorted(os.listdir(base)):
        temp_path = os.path.join(base, zone, 'temp')
        try:
            raw = int(open(temp_path).read().strip())
            return raw / 1000.0
        except Exception:
            continue
    return None


class CPUMonitor:
    def __init__(self):
        self._prev_stat: dict | None = None
        self._prev_time: float = 0.0

    def update(self) -> dict:
        curr_stat = _read_stat()

        # First call — no previous data yet, return zeros
        if self._prev_stat is None:
            self._prev_stat = curr_stat
            self._prev_time = time.monotonic()
            # Small sleep so next call has delta
            time.sleep(0.1)
            curr_stat = _read_stat()

        # Overall CPU %
        usage_total = _cpu_pct(self._prev_stat.get('cpu', {}),
                                curr_stat.get('cpu', {}))

        # Per-core %
        per_core = []
        i = 0
        while True:
            key = f'cpu{i}'
            if key not in curr_stat:
                break
            if key in self._prev_stat:
                per_core.append(_cpu_pct(self._prev_stat[key], curr_stat[key]))
            else:
                per_core.append(0.0)
            i += 1

        self._prev_stat = curr_stat
        self._prev_time = time.monotonic()

        cpuinfo = _read_cpuinfo()

        return {
            'usage_percent':      usage_total,
            'usage_per_core':     per_core,
            'core_count_physical': cpuinfo['physical'],
            'core_count_logical':  cpuinfo['logical'],
            'model_name':          cpuinfo['model'],
            'frequency_current':   cpuinfo['mhz'],
            'temperature':         _read_temperature(),
            'load_average':        _read_loadavg(),
            'uptime':              _read_uptime(),
        }
