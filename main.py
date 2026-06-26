"""
System Monitor — /proc edition
Reads everything directly from /proc and /sys. Zero extra dependencies beyond PyQt6.
Run:  python main.py
"""
import sys
import collections
import platform

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QProgressBar, QTabWidget, QGroupBox, QGridLayout,
    QScrollArea, QComboBox, QPushButton, QStatusBar, QSizePolicy, QFrame
)
from PyQt6.QtCore import Qt, QTimer,QPointF
from PyQt6.QtGui import QPainter, QColor, QPen, QPolygonF, QFont

from cpu_monitor     import CPUMonitor
from memory_monitor  import MemoryMonitor
from disk_monitor    import DiskMonitor
from network_monitor import NetworkMonitor
from gpu_monitor     import GPUMonitor
from helpers         import format_bytes, format_temperature, format_frequency, format_speed

# ── Palette ───────────────────────────────────────────────────────────────────
C_BG     = "#1e1e2e"
C_PANEL  = "#2a2a3e"
C_TEXT   = "#cdd6f4"
C_GREEN  = "#a6e3a1"
C_YELLOW = "#f9e2af"
C_RED    = "#f38ba8"
C_BLUE   = "#89b4fa"
C_PURPLE = "#cba6f7"
C_TEAL   = "#94e2d5"
C_GRAY   = "#6c7086"


def usage_color(pct: float) -> str:
    if pct >= 90: return C_RED
    if pct >= 70: return C_YELLOW
    return C_GREEN


def bar_css(color: str) -> str:
    return (
        f"QProgressBar{{border:1px solid #45475a;border-radius:3px;"
        f"background:#11111b;color:{C_TEXT};text-align:center;}}"
        f"QProgressBar::chunk{{background:{color};border-radius:3px;}}"
    )


# ── Mini rolling graph (pure Qt painting) ────────────────────────────────────
class MiniGraph(QWidget):
    def __init__(self, length: int = 60, colors: list[str] | None = None,
                 labels: list[str] | None = None, parent=None):
        super().__init__(parent)
        self.length = length
        self.colors = colors or [C_GREEN]
        self.labels = labels or []
        self.series: list[collections.deque] = [
            collections.deque([0.0] * length, maxlen=length)
            for _ in self.colors
        ]
        self.setMinimumHeight(80)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def push(self, *values):
        for dq, v in zip(self.series, values):
            dq.append(max(0.0, min(100.0, float(v))))
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()

        # Background
        p.fillRect(0, 0, w, h, QColor(C_BG))

        # Horizontal grid lines at 25 / 50 / 75 %
        p.setPen(QPen(QColor(69, 71, 90, 150), 1))
        for pct in (25, 50, 75):
            y = int(h - h * pct / 100)
            p.drawLine(0, y, w, y)

        n = self.length
        if n < 2:
            p.end()
            return

        x_step = w / (n - 1)

        for dq, hex_col in zip(self.series, self.colors):
            pts = list(dq)
            color = QColor(hex_col)

            # Filled area
            fill = QColor(color)
            fill.setAlpha(45)
            poly = QPolygonF()
            poly.append(QPointF(0.0, float(h)))
            for i, v in enumerate(pts):
                poly.append(QPointF(i * x_step, h - h * v / 100))
            poly.append(QPointF((n - 1) * x_step, float(h)))
            p.setPen(QPen(Qt.PenStyle.NoPen))
            p.setBrush(fill)
            p.drawPolygon(poly)

            # Line
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(color, 1.5))
            for i in range(1, n):
                x1 = (i - 1) * x_step
                y1 = h - h * pts[i - 1] / 100
                x2 = i * x_step
                y2 = h - h * pts[i] / 100
                p.drawLine(int(x1), int(y1), int(x2), int(y2))

        # Legend (bottom-right)
        if self.labels:
            p.setFont(QFont('monospace', 8))
            x_off = 4
            for label, hex_col in zip(self.labels, self.colors):
                p.setPen(QPen(QColor(hex_col), 1))
                p.drawText(w - 90 + x_off, h - 4, f"■ {label}")
                x_off += 55

        p.end()


# ── Helper widget builders ────────────────────────────────────────────────────
def make_section(title: str) -> QGroupBox:
    g = QGroupBox(title)
    g.setStyleSheet(
        f"QGroupBox{{color:{C_TEXT};border:1px solid #45475a;border-radius:5px;"
        f"margin-top:12px;font-weight:bold;padding-top:4px;}}"
        f"QGroupBox::title{{subcontrol-origin:margin;left:10px;padding:0 4px;"
        f"color:{C_TEAL};}}"
    )
    return g


def kv(key: str) -> tuple[QLabel, QLabel]:
    k = QLabel(key + ":")
    k.setStyleSheet(f"color:{C_GRAY};font-size:11px;")
    v = QLabel("--")
    v.setStyleSheet(f"color:{C_TEXT};font-size:11px;")
    return k, v


def make_bar(height: int = 18) -> QProgressBar:
    b = QProgressBar()
    b.setRange(0, 100)
    b.setFixedHeight(height)
    b.setTextVisible(False)
    b.setStyleSheet(bar_css(C_GREEN))
    return b


def pct_label() -> QLabel:
    l = QLabel("0 %")
    l.setMinimumWidth(48)
    l.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    l.setStyleSheet(f"color:{C_TEXT};font-size:12px;font-weight:bold;")
    return l


# ═══════════════════════════════════════════════════════════════════════════════
#  CPU Tab
# ═══════════════════════════════════════════════════════════════════════════════
class CPUTab(QScrollArea):
    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._core_bars: list[tuple[QProgressBar, QLabel]] = []

        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setSpacing(8)
        self.setWidget(root)

        # ── Overall usage ─────────────────────────────────────────────────
        s1 = make_section("Overall CPU Usage")
        vl = QVBoxLayout(s1)
        row = QHBoxLayout()
        self.bar_total = make_bar(24)
        self.lbl_pct   = pct_label()
        row.addWidget(self.bar_total)
        row.addWidget(self.lbl_pct)
        vl.addLayout(row)
        self.graph = MiniGraph(60, [C_GREEN], ["Usage"])
        vl.addWidget(self.graph)
        layout.addWidget(s1)

        # ── Details ───────────────────────────────────────────────────────
        s2 = make_section("Details")
        dg = QGridLayout(s2)
        self._d: dict[str, QLabel] = {}
        items = [("Model", "model"), ("Frequency", "freq"),
                 ("Temperature", "temp"), ("Physical Cores", "phys"),
                 ("Logical Cores", "logi"), ("Load Avg 1/5/15m", "load"),
                 ("Uptime", "uptime")]
        for i, (k, a) in enumerate(items):
            kl, vl2 = kv(k)
            dg.addWidget(kl,  i // 2,  (i % 2) * 2)
            dg.addWidget(vl2, i // 2,  (i % 2) * 2 + 1)
            self._d[a] = vl2
        layout.addWidget(s2)

        # ── Per-core ──────────────────────────────────────────────────────
        self.s3 = make_section("Per-Core Usage")
        self.core_grid = QGridLayout(self.s3)
        layout.addWidget(self.s3)
        layout.addStretch()

    def update(self, info: dict):
        if not info:
            return
        pct = info.get('usage_percent', 0)
        self.bar_total.setValue(int(pct))
        self.bar_total.setStyleSheet(bar_css(usage_color(pct)))
        self.lbl_pct.setText(f"{pct:.1f} %")
        self.graph.push(pct)

        d = self._d
        d['model'].setText(info.get('model_name', '--'))
        d['freq'].setText(format_frequency(info.get('frequency_current')))
        d['temp'].setText(format_temperature(info.get('temperature')))
        d['phys'].setText(str(info.get('core_count_physical', '--')))
        d['logi'].setText(str(info.get('core_count_logical', '--')))
        la = info.get('load_average', (0, 0, 0))
        d['load'].setText(f"{la[0]:.2f} / {la[1]:.2f} / {la[2]:.2f}")
        d['uptime'].setText(info.get('uptime', '--'))

        cores = info.get('usage_per_core', [])
        if len(cores) != len(self._core_bars):
            self._rebuild_cores(len(cores))
        for (bar, lbl), v in zip(self._core_bars, cores):
            bar.setValue(int(v))
            bar.setStyleSheet(bar_css(usage_color(v)))
            lbl.setText(f"{v:.0f}%")

    def _rebuild_cores(self, n: int):
        for i in reversed(range(self.core_grid.count())):
            w = self.core_grid.itemAt(i).widget()
            if w: w.deleteLater()
        self._core_bars.clear()
        cols = 4
        for i in range(n):
            cell = QWidget()
            cl = QVBoxLayout(cell)
            cl.setContentsMargins(2, 2, 2, 2)
            cl.setSpacing(2)
            lname = QLabel(f"C{i}")
            lname.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lname.setStyleSheet(f"color:{C_GRAY};font-size:10px;")
            bar = make_bar(14)
            lval = QLabel("0%")
            lval.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lval.setStyleSheet(f"color:{C_TEXT};font-size:10px;")
            cl.addWidget(lname); cl.addWidget(bar); cl.addWidget(lval)
            self.core_grid.addWidget(cell, i // cols, i % cols)
            self._core_bars.append((bar, lval))


# ═══════════════════════════════════════════════════════════════════════════════
#  Memory Tab
# ═══════════════════════════════════════════════════════════════════════════════
class MemoryTab(QScrollArea):
    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setSpacing(8)
        self.setWidget(root)

        # RAM
        s1 = make_section("RAM")
        vl = QVBoxLayout(s1)
        row = QHBoxLayout()
        self.bar_ram = make_bar(24)
        self.lbl_ram = pct_label()
        row.addWidget(self.bar_ram); row.addWidget(self.lbl_ram)
        vl.addLayout(row)
        self.graph = MiniGraph(60, [C_BLUE, C_YELLOW], ["RAM", "Swap"])
        vl.addWidget(self.graph)
        dg = QGridLayout()
        self._r: dict[str, QLabel] = {}
        for i, (k, a) in enumerate([("Total","total"),("Used","used"),
                                      ("Available","avail"),("Cached","cached"),
                                      ("Buffers","buffers")]):
            kl, vl2 = kv(k)
            dg.addWidget(kl, i//2, (i%2)*2); dg.addWidget(vl2, i//2, (i%2)*2+1)
            self._r[a] = vl2
        vl.addLayout(dg)
        layout.addWidget(s1)

        # Swap
        s2 = make_section("Swap")
        vl2 = QVBoxLayout(s2)
        row2 = QHBoxLayout()
        self.bar_swap = make_bar(24)
        self.bar_swap.setStyleSheet(bar_css(C_YELLOW))
        self.lbl_swap = pct_label()
        row2.addWidget(self.bar_swap); row2.addWidget(self.lbl_swap)
        vl2.addLayout(row2)
        dg2 = QGridLayout()
        self._s: dict[str, QLabel] = {}
        for i, (k, a) in enumerate([("Total","stotal"),("Used","sused"),("Free","sfree")]):
            kl, vl3 = kv(k)
            dg2.addWidget(kl, 0, i*2); dg2.addWidget(vl3, 0, i*2+1)
            self._s[a] = vl3
        vl2.addLayout(dg2)
        layout.addWidget(s2)
        layout.addStretch()

    def update(self, info: dict):
        if not info: return
        pct = info.get('percent', 0)
        self.bar_ram.setValue(int(pct))
        self.bar_ram.setStyleSheet(bar_css(usage_color(pct)))
        self.lbl_ram.setText(f"{pct:.1f} %")

        self._r['total'].setText(format_bytes(info.get('total', 0)))
        self._r['used'].setText(format_bytes(info.get('used', 0)))
        self._r['avail'].setText(format_bytes(info.get('available', 0)))
        self._r['cached'].setText(format_bytes(info.get('cached', 0)))
        self._r['buffers'].setText(format_bytes(info.get('buffers', 0)))

        spct = info.get('swap_percent', 0)
        self.bar_swap.setValue(int(spct))
        self.bar_swap.setStyleSheet(bar_css(usage_color(spct)))
        self.lbl_swap.setText(f"{spct:.1f} %")
        self._s['stotal'].setText(format_bytes(info.get('swap_total', 0)))
        self._s['sused'].setText(format_bytes(info.get('swap_used', 0)))
        self._s['sfree'].setText(format_bytes(info.get('swap_free', 0)))

        self.graph.push(pct, spct)


# ═══════════════════════════════════════════════════════════════════════════════
#  Disk Tab
# ═══════════════════════════════════════════════════════════════════════════════
class DiskTab(QScrollArea):
    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._rows: dict[str, dict] = {}

        self._container = QWidget()
        self._vbox = QVBoxLayout(self._container)
        self._vbox.setSpacing(8)
        self._vbox.addStretch()
        self.setWidget(self._container)

    def update(self, info: dict):
        if not info: return
        for mnt, data in info.get('partitions', {}).items():
            if mnt not in self._rows:
                self._add_row(mnt)
            row = self._rows[mnt]
            pct = data.get('percent', 0)
            row['bar'].setValue(int(pct))
            row['bar'].setStyleSheet(bar_css(usage_color(pct)))
            row['pct'].setText(f"{pct:.1f} %")
            row['used'].setText(format_bytes(data.get('used', 0)))
            row['total'].setText(format_bytes(data.get('total', 0)))
            row['free'].setText(format_bytes(data.get('free', 0)))
            row['fs'].setText(data.get('fstype', '--'))
            row['dev'].setText(data.get('device', '--'))

    def _add_row(self, mnt: str):
        s = make_section(mnt)
        gl = QVBoxLayout(s)
        row = QHBoxLayout()
        bar = make_bar(20)
        plbl = pct_label()
        row.addWidget(bar); row.addWidget(plbl)
        gl.addLayout(row)
        dg = QGridLayout()
        refs: dict[str, QLabel] = {'bar': bar, 'pct': plbl}
        for i, (k, a) in enumerate([("Device","dev"),("Filesystem","fs"),
                                      ("Used","used"),("Total","total"),("Free","free")]):
            kl, vl = kv(k)
            dg.addWidget(kl, i//2, (i%2)*2); dg.addWidget(vl, i//2, (i%2)*2+1)
            refs[a] = vl
        gl.addLayout(dg)
        # Insert before the trailing stretch
        self._vbox.insertWidget(self._vbox.count() - 1, s)
        self._rows[mnt] = refs


# ═══════════════════════════════════════════════════════════════════════════════
#  Network Tab
# ═══════════════════════════════════════════════════════════════════════════════
class NetworkTab(QScrollArea):
    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._rows: dict[str, dict] = {}

        self._container = QWidget()
        self._vbox = QVBoxLayout(self._container)
        self._vbox.setSpacing(8)
        self._vbox.addStretch()
        self.setWidget(self._container)

    def update(self, info: dict):
        if not info: return
        for nic, data in info.get('interfaces', {}).items():
            if nic not in self._rows:
                self._add_row(nic)
            row = self._rows[nic]
            row['graph'].push(
                min(data.get('rx_speed', 0) / 125_000, 100),  # scale to 100 Mbps
                min(data.get('tx_speed', 0) / 125_000, 100),
            )
            row['rx_spd'].setText(format_speed(data.get('rx_speed', 0)))
            row['tx_spd'].setText(format_speed(data.get('tx_speed', 0)))
            row['rx_tot'].setText(format_bytes(data.get('rx_bytes', 0)))
            row['tx_tot'].setText(format_bytes(data.get('tx_bytes', 0)))
            row['rx_err'].setText(str(data.get('rx_errs', 0)))
            row['tx_err'].setText(str(data.get('tx_errs', 0)))
            row['addrs'].setText(', '.join(data.get('addresses', [])) or '--')

    def _add_row(self, nic: str):
        s = make_section(nic)
        gl = QVBoxLayout(s)
        graph = MiniGraph(60, [C_TEAL, C_PURPLE], ["↓ RX", "↑ TX"])
        gl.addWidget(graph)
        dg = QGridLayout()
        refs: dict[str, QLabel] = {'graph': graph}
        for i, (k, a) in enumerate([("↓ RX Speed","rx_spd"),("↑ TX Speed","tx_spd"),
                                      ("Total Received","rx_tot"),("Total Sent","tx_tot"),
                                      ("RX Errors","rx_err"),("TX Errors","tx_err"),
                                      ("IP Addresses","addrs")]):
            kl, vl = kv(k)
            dg.addWidget(kl, i//2, (i%2)*2); dg.addWidget(vl, i//2, (i%2)*2+1)
            refs[a] = vl
        gl.addLayout(dg)
        self._vbox.insertWidget(self._vbox.count() - 1, s)
        self._rows[nic] = refs


# ═══════════════════════════════════════════════════════════════════════════════
#  GPU Tab
# ═══════════════════════════════════════════════════════════════════════════════
class GPUTab(QScrollArea):
    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._rows: dict[int, dict] = {}

        self._container = QWidget()
        self._vbox = QVBoxLayout(self._container)
        self._vbox.setSpacing(8)
        self._no_gpu = QLabel("No GPU detected\n(nvidia-smi not found and no AMD GPU in /sys/class/drm)")
        self._no_gpu.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._no_gpu.setStyleSheet(f"color:{C_GRAY};font-size:13px;padding:30px;")
        self._vbox.addWidget(self._no_gpu)
        self._vbox.addStretch()
        self.setWidget(self._container)

    def update(self, info: dict):
        if not info: return
        gpus = info.get('gpus', [])
        if gpus and self._no_gpu.isVisible():
            self._no_gpu.hide()
        for gd in gpus:
            idx = gd.get('index', 0)
            if idx not in self._rows:
                self._add_row(idx, gd.get('name', f'GPU {idx}'))
            row = self._rows[idx]

            util = gd.get('utilization', 0) or 0
            mt   = gd.get('mem_total', 0) or 0
            mu   = gd.get('mem_used', 0) or 0
            mpct = (mu / mt * 100) if mt else 0

            row['bar_u'].setValue(int(util))
            row['bar_u'].setStyleSheet(bar_css(usage_color(util)))
            row['lbl_u'].setText(f"{util:.0f} %")
            row['bar_m'].setValue(int(mpct))
            row['bar_m'].setStyleSheet(bar_css(usage_color(mpct)))
            row['lbl_m'].setText(f"{mpct:.1f} %")
            row['temp'].setText(format_temperature(gd.get('temperature')))
            p = gd.get('power')
            row['power'].setText(f"{p:.1f} W" if p is not None else '--')
            f_ = gd.get('fan')
            row['fan'].setText(f"{f_:.0f} %" if f_ is not None else '--')
            gc = gd.get('gpu_clock')
            row['gclk'].setText(format_frequency(gc))
            mc = gd.get('mem_clock')
            row['mclk'].setText(format_frequency(mc))
            row['mused'].setText(format_bytes(mu))
            row['mtot'].setText(format_bytes(mt))
            row['graph'].push(util, mpct)

    def _add_row(self, idx: int, name: str):
        s = make_section(f"GPU {idx}: {name}")
        gl = QVBoxLayout(s)
        graph = MiniGraph(60, [C_GREEN, C_PURPLE], ["GPU", "VRAM"])
        gl.addWidget(graph)

        for label, bar_attr, lbl_attr in [
            ("GPU Utilisation", "bar_u", "lbl_u"),
            ("VRAM Usage",      "bar_m", "lbl_m"),
        ]:
            row = QHBoxLayout()
            kl = QLabel(label + ":")
            kl.setStyleSheet(f"color:{C_GRAY};font-size:11px;")
            kl.setMinimumWidth(110)
            bar = make_bar(20)
            lbl = pct_label()
            row.addWidget(kl); row.addWidget(bar); row.addWidget(lbl)
            gl.addLayout(row)

        dg = QGridLayout()
        refs: dict[str, QLabel] = {'graph': graph}
        # Grab the two bars/labels we just added
        bars_lbls = []
        for ch in s.findChildren(QProgressBar):
            bars_lbls.append(ch)
        bar_u = bars_lbls[0] if len(bars_lbls) > 0 else make_bar()
        bar_m = bars_lbls[1] if len(bars_lbls) > 1 else make_bar()
        lbls = [w for w in s.findChildren(QLabel)
                if w.minimumWidth() == 48]
        lbl_u = lbls[0] if len(lbls) > 0 else QLabel()
        lbl_m = lbls[1] if len(lbls) > 1 else QLabel()
        refs.update({'bar_u': bar_u, 'lbl_u': lbl_u,
                     'bar_m': bar_m, 'lbl_m': lbl_m})

        for i, (k, a) in enumerate([("Temperature","temp"),("Power","power"),
                                      ("Fan Speed","fan"),("GPU Clock","gclk"),
                                      ("Mem Clock","mclk"),("VRAM Used","mused"),
                                      ("VRAM Total","mtot")]):
            kl2, vl = kv(k)
            dg.addWidget(kl2, i//2, (i%2)*2); dg.addWidget(vl, i//2, (i%2)*2+1)
            refs[a] = vl
        gl.addLayout(dg)
        self._vbox.insertWidget(self._vbox.count() - 1, s)
        self._rows[idx] = refs


# ═══════════════════════════════════════════════════════════════════════════════
#  Main Window
# ═══════════════════════════════════════════════════════════════════════════════
APP_STYLE = f"""
QMainWindow, QWidget, QScrollArea, QAbstractScrollArea {{
    background:{C_BG}; color:{C_TEXT}; font-family:sans-serif; font-size:12px;
}}
QTabWidget::pane  {{ border:1px solid #45475a; border-radius:4px; }}
QTabBar::tab      {{ background:{C_PANEL}; color:{C_GRAY}; padding:6px 16px;
                     border:1px solid #45475a; border-bottom:none;
                     border-radius:4px 4px 0 0; margin-right:2px; }}
QTabBar::tab:selected {{ background:{C_BG}; color:{C_TEAL}; }}
QTabBar::tab:hover    {{ color:{C_TEXT}; }}
QComboBox {{ background:{C_PANEL}; color:{C_TEXT}; border:1px solid #45475a;
             border-radius:3px; padding:2px 8px; }}
QComboBox::drop-down {{ border:none; }}
QPushButton {{ background:{C_PANEL}; color:{C_TEXT}; border:1px solid #45475a;
               border-radius:4px; padding:4px 14px; }}
QPushButton:hover  {{ background:#313244; }}
QPushButton:pressed{{ background:#1e1e2e; }}
QScrollBar:vertical   {{ background:{C_BG}; width:7px; border:none; }}
QScrollBar::handle:vertical {{ background:#45475a; border-radius:3px; min-height:20px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
QStatusBar {{ background:{C_PANEL}; color:{C_GRAY}; font-size:11px; }}
QLabel {{ color:{C_TEXT}; }}
"""


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("System Monitor  [/proc edition]")
        self.setMinimumSize(920, 680)

        self._monitors = {
            'cpu':  CPUMonitor(),
            'mem':  MemoryMonitor(),
            'disk': DiskMonitor(),
            'net':  NetworkMonitor(),
            'gpu':  GPUMonitor(),
        }
        self._interval = 1000
        self._running  = False

        self._build_ui()
        self.setStyleSheet(APP_STYLE)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._toggle()  # start immediately

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(8, 8, 8, 6)
        root.setSpacing(6)

        # Toolbar
        tb = QHBoxLayout()
        self.btn = QPushButton("⏸  Pause")
        self.btn.setFixedHeight(28)
        self.btn.clicked.connect(self._toggle)
        tb.addWidget(self.btn)

        tb.addWidget(QLabel("  Refresh:"))
        self.cb = QComboBox()
        self.cb.addItems(["0.5 s", "1 s", "2 s", "5 s"])
        self.cb.setCurrentIndex(1)
        self.cb.currentIndexChanged.connect(self._change_rate)
        tb.addWidget(self.cb)

        tb.addStretch()
        info = QLabel(f"{platform.node()}  ·  {platform.system()} {platform.release()}  ·  Python {platform.python_version()}")
        info.setStyleSheet(f"color:{C_GRAY};font-size:11px;")
        tb.addWidget(info)
        root.addLayout(tb)

        # Separator
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet("color:#45475a;")
        root.addWidget(line)

        # Tabs
        self.tabs = QTabWidget()
        self.t_cpu  = CPUTab()
        self.t_mem  = MemoryTab()
        self.t_disk = DiskTab()
        self.t_net  = NetworkTab()
        self.t_gpu  = GPUTab()
        self.tabs.addTab(self.t_cpu,  "🖥  CPU")
        self.tabs.addTab(self.t_mem,  "🧠  Memory")
        self.tabs.addTab(self.t_disk, "💾  Disk")
        self.tabs.addTab(self.t_net,  "🌐  Network")
        self.tabs.addTab(self.t_gpu,  "🎮  GPU")
        root.addWidget(self.tabs)

        # Status bar
        sb = QStatusBar()
        self.setStatusBar(sb)
        self._sb_cpu  = QLabel("CPU: --")
        self._sb_mem  = QLabel("MEM: --")
        self._sb_src  = QLabel("Source: /proc  |  /sys")
        self._sb_src.setStyleSheet(f"color:{C_GRAY};")
        for w in (self._sb_cpu, self._sb_mem):
            sb.addPermanentWidget(w)
        sb.addWidget(self._sb_src)
        self._sb = sb

    def _toggle(self):
        if not self._running:
            self._running = True
            self._timer.start(self._interval)
            self.btn.setText("⏸  Pause")
            self._sb.showMessage("Monitoring …")
        else:
            self._running = False
            self._timer.stop()
            self.btn.setText("▶  Resume")
            self._sb.showMessage("Paused")

    def _change_rate(self, i):
        self._interval = [500, 1000, 2000, 5000][i]
        if self._running:
            self._timer.setInterval(self._interval)

    def _tick(self):
        try:
            m = self._monitors
            cpu  = m['cpu'].update()
            mem  = m['mem'].update()
            disk = m['disk'].update()
            net  = m['net'].update()
            gpu  = m['gpu'].update()

            self.t_cpu.update(cpu)
            self.t_mem.update(mem)
            self.t_disk.update(disk)
            self.t_net.update(net)
            self.t_gpu.update(gpu)

            self._sb_cpu.setText(f"CPU: {cpu.get('usage_percent', 0):.1f}%")
            self._sb_mem.setText(f"MEM: {mem.get('percent', 0):.1f}%")
        except Exception as e:
            self._sb.showMessage(f"Error: {e}")


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("System Monitor")
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
