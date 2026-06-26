
import os
import time


# Filesystem types to skip (virtual / pseudo filesystems)
_SKIP_FS = frozenset({
    'proc', 'sysfs', 'devtmpfs', 'devpts', 'tmpfs', 'cgroup', 'cgroup2',
    'pstore', 'securityfs', 'debugfs', 'tracefs', 'configfs', 'mqueue',
    'hugetlbfs', 'fusectl', 'fuse.gvfsd-fuse', 'nsfs', 'bpf', 'overlay',
    'autofs', 'rpc_pipefs', 'nfsd', 'squashfs',
})

# Mount-point prefixes to skip
_SKIP_MNT = ('/proc', '/sys', '/dev', '/run/user', '/snap')


def _read(path: str) -> str:
    with open(path, 'r') as f:
        return f.read()


def _parse_mounts() -> list[dict]:
    """Parse /proc/mounts → list of relevant mount dicts."""
    mounts = []
    seen_devs = set()
    for line in _read('/proc/mounts').splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        device, mountpoint, fstype = parts[0], parts[1], parts[2]

        # Skip virtual/pseudo filesystems
        if fstype in _SKIP_FS:
            continue
        if any(mountpoint.startswith(p) for p in _SKIP_MNT):
            continue
        # Skip duplicate devices (bind mounts)
        if device in seen_devs:
            continue
        seen_devs.add(device)

        mounts.append({'device': device, 'mountpoint': mountpoint, 'fstype': fstype})
    return mounts


def _disk_usage(mountpoint: str) -> dict | None:
    """Use os.statvfs() (raw POSIX syscall) to get usage for a mount point."""
    try:
        st = os.statvfs(mountpoint)
        block = st.f_frsize or st.f_bsize
        total = st.f_blocks * block
        free  = st.f_bfree  * block
        avail = st.f_bavail * block          # non-root available
        used  = total - free
        pct   = (used / total * 100) if total else 0.0
        return {
            'total':   total,
            'used':    used,
            'free':    avail,
            'percent': pct,
        }
    except (PermissionError, OSError):
        return None


def _parse_diskstats() -> dict:
    """
    Parse /proc/diskstats.
    Each line: major minor name rd_ios rd_merges rd_sectors rd_ticks
                                wr_ios wr_merges wr_sectors wr_ticks
                                in_flight io_ticks time_in_queue ...
    Sectors are 512 bytes each.
    """
    stats = {}
    try:
        for line in _read('/proc/diskstats').splitlines():
            parts = line.split()
            if len(parts) < 14:
                continue
            name       = parts[2]
            rd_sectors = int(parts[5])
            wr_sectors = int(parts[9])
            rd_ticks   = int(parts[6])   # ms
            wr_ticks   = int(parts[10])  # ms
            stats[name] = {
                'read_bytes':  rd_sectors * 512,
                'write_bytes': wr_sectors * 512,
                'read_ms':     rd_ticks,
                'write_ms':    wr_ticks,
            }
    except Exception:
        pass
    return stats


class DiskMonitor:
    def __init__(self):
        self._prev_io: dict   = {}
        self._prev_time: float = 0.0

    def update(self) -> dict:
        mounts = _parse_mounts()
        curr_io = _parse_diskstats()
        now = time.monotonic()

        partitions = {}
        for m in mounts:
            usage = _disk_usage(m['mountpoint'])
            if usage is None:
                continue
            partitions[m['mountpoint']] = {
                'device':    m['device'],
                'fstype':    m['fstype'],
                **usage,
            }

        # Compute I/O speed (bytes/sec) per device
        io_speed = {}
        dt = now - self._prev_time if self._prev_time else 0
        if dt > 0:
            for name, curr in curr_io.items():
                prev = self._prev_io.get(name)
                if prev:
                    io_speed[name] = {
                        'read_bps':  max(0, curr['read_bytes']  - prev['read_bytes'])  / dt,
                        'write_bps': max(0, curr['write_bytes'] - prev['write_bytes']) / dt,
                    }

        self._prev_io   = curr_io
        self._prev_time = now

        return {
            'partitions': partitions,
            'io_speed':   io_speed,
            'io_totals':  curr_io,
        }
