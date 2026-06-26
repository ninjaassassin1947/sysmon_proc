# System Monitor — /proc edition

Reads **all system data directly from `/proc` and `/sys`**.  
Zero third-party dependencies beyond PyQt6 for the GUI.

## Install & run

```bash
pip install PyQt6
python main.py
```

That's it. No `psutil`, no `matplotlib`, no other packages.

## Data sources

| Monitor | Source |
|---------|--------|
| CPU usage % | `/proc/stat` (user/nice/system/idle/iowait ticks delta) |
| Per-core usage | `/proc/stat` cpu0, cpu1 … lines |
| CPU model / frequency | `/proc/cpuinfo` |
| Load average | `/proc/loadavg` |
| Uptime | `/proc/uptime` |
| Temperature | `/sys/class/thermal/thermal_zone*/temp` |
| RAM / Swap | `/proc/meminfo` |
| Swap partitions | `/proc/swaps` |
| Disk partitions | `/proc/mounts` → filtered → `os.statvfs()` |
| Disk I/O speed | `/proc/diskstats` (sector delta / time) |
| Network counters | `/proc/net/dev` |
| Network speed | `/proc/net/dev` delta / time |
| IPv4 addresses | `/proc/net/fib_trie` + `/proc/net/route` |
| IPv6 addresses | `/proc/net/if_inet6` |
| GPU (NVIDIA) | `nvidia-smi` subprocess (no library) |
| GPU (AMD) | `/sys/class/drm/card*/device/gpu_busy_percent` etc. |

## File layout

```
sysmon_proc/
├── main.py           # Full GUI (tabs, graphs, main window)
├── cpu_monitor.py    # /proc/stat + /proc/cpuinfo + /sys/class/thermal
├── memory_monitor.py # /proc/meminfo + /proc/swaps
├── disk_monitor.py   # /proc/mounts + os.statvfs + /proc/diskstats
├── network_monitor.py# /proc/net/dev + /proc/net/fib_trie
├── gpu_monitor.py    # nvidia-smi / /sys/class/drm (AMD)
├── helpers.py        # format_bytes, format_temperature, etc.
└── requirements.txt
```
