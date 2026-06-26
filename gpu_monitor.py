
import subprocess
import os


def _nvidia_available() -> bool:
    try:
        r = subprocess.run(['nvidia-smi', '--query-gpu=name',
                            '--format=csv,noheader'],
                           capture_output=True, text=True, timeout=3)
        return r.returncode == 0
    except Exception:
        return False


def _read_nvidia() -> list[dict]:
    fields = (
        'index,name,'
        'utilization.gpu,utilization.memory,'
        'memory.total,memory.used,memory.free,'
        'temperature.gpu,power.draw,fan.speed,'
        'clocks.current.graphics,clocks.current.memory'
    )
    try:
        r = subprocess.run(
            ['nvidia-smi', f'--query-gpu={fields}',
             '--format=csv,noheader,nounits'],
            capture_output=True, text=True, timeout=5)
        if r.returncode != 0:
            return []

        gpus = []
        for line in r.stdout.strip().splitlines():
            vals = [v.strip() for v in line.split(',')]

            def fv(i, default=None):
                try:
                    v = vals[i]
                    return float(v) if v not in ('', '[Not Supported]', 'N/A') else default
                except (IndexError, ValueError):
                    return default

            MiB = 1024 * 1024
            gpus.append({
                'index':       int(fv(0) or 0),
                'name':        vals[1] if len(vals) > 1 else 'Unknown GPU',
                'utilization': fv(2, 0.0),
                'mem_util':    fv(3, 0.0),
                'mem_total':   int((fv(4) or 0) * MiB),
                'mem_used':    int((fv(5) or 0) * MiB),
                'mem_free':    int((fv(6) or 0) * MiB),
                'temperature': fv(7),
                'power':       fv(8),
                'fan':         fv(9),
                'gpu_clock':   fv(10),
                'mem_clock':   fv(11),
                'vendor':      'nvidia',
            })
        return gpus
    except Exception:
        return []


def _read_amd() -> list[dict]:
    """
    AMD GPU via /sys/class/drm/card*/device/
    Files of interest:
      gpu_busy_percent      → utilisation %
      mem_info_vram_total   → VRAM total bytes
      mem_info_vram_used    → VRAM used bytes
      hwmon/hwmon*/temp1_input → temp in millidegrees
    """
    gpus = []
    drm = '/sys/class/drm'
    if not os.path.isdir(drm):
        return gpus

    def rfile(path):
        try:
            return open(path).read().strip()
        except Exception:
            return None

    idx = 0
    for card in sorted(os.listdir(drm)):
        if not card.startswith('card') or '-' in card:
            continue
        dev = os.path.join(drm, card, 'device')
        if not os.path.isdir(dev):
            continue

        # Check it's AMD
        vendor_path = os.path.join(dev, 'vendor')
        vendor = rfile(vendor_path) or ''
        if '0x1002' not in vendor:   # AMD PCI vendor ID
            continue

        util  = rfile(os.path.join(dev, 'gpu_busy_percent'))
        vtot  = rfile(os.path.join(dev, 'mem_info_vram_total'))
        vused = rfile(os.path.join(dev, 'mem_info_vram_used'))

        # Temperature via hwmon
        temp = None
        hwmon_base = os.path.join(dev, 'hwmon')
        if os.path.isdir(hwmon_base):
            for hw in os.listdir(hwmon_base):
                t = rfile(os.path.join(hwmon_base, hw, 'temp1_input'))
                if t:
                    try:
                        temp = int(t) / 1000.0
                    except ValueError:
                        pass
                    break

        mem_total = int(vtot)  if vtot  else 0
        mem_used  = int(vused) if vused else 0
        mem_free  = max(0, mem_total - mem_used)
        util_pct  = float(util) if util else 0.0
        mem_pct   = (mem_used / mem_total * 100) if mem_total else 0.0

        gpus.append({
            'index':       idx,
            'name':        f'AMD GPU (card{card[4:]})',
            'utilization': util_pct,
            'mem_util':    mem_pct,
            'mem_total':   mem_total,
            'mem_used':    mem_used,
            'mem_free':    mem_free,
            'temperature': temp,
            'power':       None,
            'fan':         None,
            'gpu_clock':   None,
            'mem_clock':   None,
            'vendor':      'amd',
        })
        idx += 1

    return gpus


class GPUMonitor:
    def __init__(self):
        self._has_nvidia = _nvidia_available()
        self._has_amd    = os.path.isdir('/sys/class/drm')

    def update(self) -> dict:
        gpus = []

        if self._has_nvidia:
            gpus.extend(_read_nvidia())

        if not gpus and self._has_amd:
            gpus.extend(_read_amd())

        return {'gpus': gpus, 'gpu_count': len(gpus)}
