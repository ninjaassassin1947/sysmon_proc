"""
Network Monitor — reads directly from:
  /proc/net/dev   → per-interface byte/packet counters
  /proc/net/if_inet6 + /proc/net/fib_trie → IP addresses
"""
import time
import os


def _read(path: str) -> str:
    with open(path, 'r') as f:
        return f.read()


def _parse_net_dev() -> dict:
    """
    Parse /proc/net/dev.

    """
    result = {}
    lines = _read('/proc/net/dev').splitlines()
    for line in lines[2:]:          # skip 2 header lines
        if ':' not in line:
            continue
        iface, _, data = line.partition(':')
        iface = iface.strip()
        vals = list(map(int, data.split()))
        if len(vals) < 16:
            continue
        result[iface] = {
            'rx_bytes':   vals[0],
            'rx_packets': vals[1],
            'rx_errs':    vals[2],
            'rx_drop':    vals[3],
            'tx_bytes':   vals[8],
            'tx_packets': vals[9],
            'tx_errs':    vals[10],
            'tx_drop':    vals[11],
        }
    return result


def _get_addresses() -> dict[str, list[str]]:
    """
    Collect IPv4 addresses from /proc/net/fib_trie (local entries)
    and IPv6 from /proc/net/if_inet6.
    """
    addrs: dict[str, list[str]] = {}

    # IPv4 via /proc/net/fib_trie
    try:
        lines = _read('/proc/net/fib_trie').splitlines()
        # LOCAL entries contain the actual interface IPs
        # Pattern: look for "32 host LOCAL" blocks and grab the address above them
        prev_addr = None
        for line in lines:
            stripped = line.strip()
            if stripped.startswith('|--') or stripped.startswith('+--'):
                # Address node
                parts = stripped.lstrip('|+- ').split('/')
                if parts:
                    prev_addr = parts[0]
            elif 'LOCAL' in stripped and prev_addr:
                # This is a local (assigned) address — but fib_trie doesn't
                # directly give us the interface. Use /proc/net/if_inet6 for v6
                # and skip loopback here; we handle iface mapping below.
                pass
    except Exception:
        pass

   
    try:
        for line in _read('/proc/net/if_inet6').splitlines():
            parts = line.split()
            if len(parts) < 6:
                continue
            raw  = parts[0]   # 32-char hex, no colons
            iface = parts[5]
            # Format as IPv6 address
            groups = [raw[i:i+4] for i in range(0, 32, 4)]
            ipv6 = ':'.join(groups)
            if iface not in addrs:
                addrs[iface] = []
            addrs[iface].append(ipv6)
    except Exception:
        pass

    # IPv4 from /proc/net/fib_trie — extract LOCAL addresses with scope
    try:
        # Pair each address with whether it's LOCAL scope
        lines = _read('/proc/net/fib_trie').splitlines()
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            if line.startswith('|-- ') or line.startswith('+-- '):
                addr_part = line.lstrip('|+- ').split('/')[0]
                # Look ahead for LOCAL
                for j in range(i + 1, min(i + 6, len(lines))):
                    if 'LOCAL' in lines[j]:
                        # This addr is assigned locally; try to find the iface
                        # from /proc/net/fib_trie header block above
                        break
            i += 1
    except Exception:
        pass

    # Most reliable: read /sys/class/net/<iface>/… for each iface
    sys_net = '/sys/class/net'
    if os.path.isdir(sys_net):
        for iface in os.listdir(sys_net):
            # Skip loopback
            if iface == 'lo':
                continue
            # Read IPv4 via kernel address file (Linux 2.6+: operstate, etc.)
            # Addresses aren't directly in sysfs; use /proc/net/fib_trie workaround:
            pass

    return addrs


def _get_ipv4_addresses() -> dict[str, list[str]]:
    
    # Build interface list from /proc/net/dev
    ifaces = set()
    try:
        for line in _read('/proc/net/dev').splitlines()[2:]:
            if ':' in line:
                ifaces.add(line.split(':')[0].strip())
    except Exception:
        pass

    # Read fib_trie and collect all LOCAL /32 addresses
    local_ips = []
    try:
        lines = _read('/proc/net/fib_trie').splitlines()
        prev_ip = None
        for line in lines:
            stripped = line.strip()
            # Address nodes look like:  |-- 10.0.0.1/32
            if '/' in stripped and (stripped.startswith('|-- ') or
                                     stripped.startswith('+-- ')):
                candidate = stripped.lstrip('|+- ').split('/')[0]
                prev_ip = candidate
            elif prev_ip and 'LOCAL' in stripped:
                local_ips.append(prev_ip)
                prev_ip = None
    except Exception:
        pass

    
    iface_ips: dict[str, list[str]] = {}
    try:
        route_lines = _read('/proc/net/route').splitlines()[1:]  # skip header
        for rline in route_lines:
            parts = rline.split()
            if len(parts) < 8:
                continue
            iface   = parts[0]
            dest_h  = int(parts[1], 16)
            mask_h  = int(parts[7], 16)
            if dest_h == 0:   # default route, skip
                continue

            # Reconstruct network from hex (little-endian)
            net_bytes = dest_h.to_bytes(4, 'little')
            msk_bytes = mask_h.to_bytes(4, 'little')
            net_int = int.from_bytes(net_bytes, 'big')
            msk_int = int.from_bytes(msk_bytes, 'big')

            for ip in local_ips:
                parts2 = ip.split('.')
                if len(parts2) != 4:
                    continue
                try:
                    ip_int = int.from_bytes(bytes(int(x) for x in parts2), 'big')
                except ValueError:
                    continue
                if (ip_int & msk_int) == (net_int & msk_int):
                    if iface not in iface_ips:
                        iface_ips[iface] = []
                    if ip not in iface_ips[iface]:
                        iface_ips[iface].append(ip)
    except Exception:
        pass

    # Fallback: if route matching found nothing, assign IPs to first non-lo iface
    if not iface_ips and local_ips:
        for iface in ifaces:
            if iface != 'lo':
                iface_ips[iface] = [ip for ip in local_ips
                                    if not ip.startswith('127.')]
                break

    return iface_ips


class NetworkMonitor:
    def __init__(self):
        self._prev: dict   = {}
        self._prev_time: float = 0.0

    def update(self) -> dict:
        curr = _parse_net_dev()
        now  = time.monotonic()
        dt   = now - self._prev_time if self._prev_time else 0

        ipv4 = _get_ipv4_addresses()
        ipv6 = _get_addresses()

        interfaces = {}
        for iface, data in curr.items():
            rx_speed = tx_speed = 0.0
            if dt > 0 and iface in self._prev:
                prev = self._prev[iface]
                rx_speed = max(0, data['rx_bytes'] - prev['rx_bytes']) / dt
                tx_speed = max(0, data['tx_bytes'] - prev['tx_bytes']) / dt

            # Merge addresses
            addresses = ipv4.get(iface, []) + ipv6.get(iface, [])
            # Deduplicate while preserving order
            seen = set()
            uniq_addrs = []
            for a in addresses:
                if a not in seen:
                    seen.add(a)
                    uniq_addrs.append(a)

            interfaces[iface] = {
                'rx_bytes':   data['rx_bytes'],
                'tx_bytes':   data['tx_bytes'],
                'rx_packets': data['rx_packets'],
                'tx_packets': data['tx_packets'],
                'rx_errs':    data['rx_errs'],
                'tx_errs':    data['tx_errs'],
                'rx_drop':    data['rx_drop'],
                'tx_drop':    data['tx_drop'],
                'rx_speed':   rx_speed,
                'tx_speed':   tx_speed,
                'addresses':  uniq_addrs,
            }

        self._prev      = curr
        self._prev_time = now

        return {'interfaces': interfaces}
