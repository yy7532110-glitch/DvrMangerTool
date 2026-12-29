"""Common controls for the local replay workspace."""

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from .recordings import wall

STYLE = """
QWidget {color:#e6edf3; font:12px 'Microsoft YaHei UI'}
QWidget#panel {background:#121821;border:1px solid #232f3d;border-radius:10px}
QWidget#low {background:#141b24;border-radius:9px}
QWidget#deep {background:#111720;border-radius:10px}
QLabel {background:transparent;border:none}
QLabel#mut {color:#8b98a9}
QLabel#heading {font-weight:600;font-size:14px}
QLabel#mono {font:13px Consolas}
QPushButton,QToolButton {border:none;border-radius:6px;background:#1f2935;padding:0 9px;min-height:28px}
QPushButton:hover,QToolButton:hover {background:#273443}
QPushButton:checked {background:rgba(74,163,255,40);color:#5cb0ff}
QPushButton#primary,QPushButton#mode:checked {background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #5cb0ff,stop:1 #2f8ae6);font-weight:600;color:white}
QPushButton#primary:hover {background:#5cb0ff}
QPushButton:disabled,QPushButton#primary:disabled {background:#1b232e;color:#6b7787}
QPushButton#mode {text-align:left;padding-left:14px;min-height:35px}
QPushButton#chip {border-radius:13px;color:#5cb0ff}
QLineEdit,QComboBox {background:#161e28;border:1px solid #273443;border-radius:6px;min-height:27px;padding:0 6px}
QLineEdit:focus,QComboBox:focus {border-color:#4aa3ff}
QComboBox:disabled {color:#6b7787}
QAbstractItemView,QScrollArea {background:transparent;border:none;outline:none;selection-background-color:#22303f}
QComboBox QAbstractItemView,QMenu,QToolTip {background:#1a222d;color:#e6edf3;border:1px solid #33506a;padding:5px}
QMenu::item {padding:9px 20px}
QMenu::item:selected {background:#273443}
QHeaderView::section {background:#18222e;color:#8b98a9;border:none;font-weight:600;height:36px}
QListWidget::item {padding:5px;border-radius:6px}
QListWidget::item:hover {background:#1b232e}
QListWidget::item:selected {background:#22303f;color:#5cb0ff}
QProgressBar {background:#273443;border:0;border-radius:4px;max-height:8px}
QProgressBar::chunk {background:#4aa3ff;border-radius:4px}
QSlider::groove:horizontal {background:#273443;height:5px;border-radius:2px}
QSlider::sub-page:horizontal {background:#4aa3ff}
QSlider::handle:horizontal {background:white;width:11px;border-radius:6px;margin:-4px 0}
QScrollBar:vertical {background:transparent;width:9px}
QScrollBar:horizontal {background:transparent;height:9px}
QScrollBar::handle {background:#33506a;border-radius:4px;min-height:22px;min-width:22px}
QScrollBar::add-line,QScrollBar::sub-line {height:0;width:0}
QScrollBar::add-page,QScrollBar::sub-page {background:transparent}
"""

ICONS = {
    "calendar": "M3 5h18v16H3z M3 10h18 M8 3v4 M16 3v4",
    "blocks": "M3 4h18v6H3z M3 14h18v6H3z M7 7h1 M7 17h1",
    "folder": "M2 5h8l3 3h9v12H2z",
    "play": "M6 3l14 9-14 9z",
    "pause": "M8 4v16 M16 4v16",
    "stop": "M5 5h14v14H5z",
    "export": "M12 2v14 M7 11l5 5 5-5 M3 16v5h18v-5",
    "live": "M2 5h14v14H2z M16 10l6-4v12l-6-4",
    "volume": "M3 9h4l5-5v16l-5-5H3z M16 8q4 4 0 8 M19 5q6 7 0 14",
    "mute": "M3 9h4l5-5v16l-5-5H3z M16 9l6 6 M22 9l-6 6",
    "local": "M3 4h18v16H3z M3 14h18 M7 17h2",
    "search": "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0 M15 15l6 6",
}


def icon(name, color="#e6edf3"):
    pix = QPixmap(32, 32)
    pix.fill(Qt.transparent)
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{ICONS[name]}" stroke="{color}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" fill="none"/></svg>'
    p = QPainter(pix)
    QSvgRenderer(svg.encode()).render(p)
    p.end()
    return QIcon(pix)


def box(parent=None, vertical=False, pad=0, gap=8):
    layout = (QVBoxLayout if vertical else QHBoxLayout)(parent)
    layout.setContentsMargins(pad, pad, pad, pad)
    layout.setSpacing(gap)
    return layout


def panel(layout, vertical=True, pad=10, gap=8, style="panel", stretch=0):
    w = QWidget()
    w.setObjectName(style)
    layout.addWidget(w, stretch)
    return box(w, vertical, pad, gap)


def label(layout, text="", style="", stretch=0):
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(style)
    if stretch:
        w.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    layout.addWidget(w, stretch)
    return w


def button(layout, text, fn, style="", image=None):
    w = QPushButton(text)
    w.setObjectName(style)
    w.setCursor(Qt.PointingHandCursor)
    if image:
        w.setIcon(icon(image))
    w.clicked.connect(fn)
    layout.addWidget(w)
    return w


class Track(QWidget):
    changed = Signal(int, int)
    committed = Signal()

    def __init__(self, dual=False):
        super().__init__()
        self.dual = dual
        self.buffered = 0
        self.start = self.lo = 0
        self.end = self.hi = 1
        self.handle = None
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(46 if dual else 22)

    def set_range(self, start, end, lo, hi):
        self.start, self.end, self.lo, self.hi = start, end, lo, hi
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        width = self.width() - 18
        x = lambda t: 9 + width * (t - self.start) / max(1, self.end - self.start)
        p.setPen(Qt.NoPen)
        spans = [(self.start, self.end, "#273443")]
        if self.buffered:
            spans.append((self.start, self.start + (self.end - self.start) * self.buffered, "#476d89"))
        spans.append((self.lo, self.hi, "#4aa3ff"))
        for a, b, color in spans:
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(x(a), 9, x(b) - x(a), 5), 2, 2)
        p.setPen(QPen(QColor("#4aa3ff"), 2))
        p.setBrush(Qt.white)
        for t in [self.lo, self.hi] if self.dual else [self.hi]:
            p.drawEllipse(QRectF(x(t) - 7, 4, 14, 14))
        if self.dual:
            p.setPen(QColor("#8b98a9"))
            for i in range(5):
                t = self.start + (self.end - self.start) * i / 4
                p.drawText(QRectF((self.width() - 70) * i / 4, 22, 70, 22), Qt.AlignCenter, wall(t))
        p.end()

    def at(self, e):
        return round(
            self.start
            + (self.end - self.start)
            * max(0, min(1, (e.position().x() - 9) / max(1, self.width() - 18)))
        )

    def mousePressEvent(self, e):
        t = self.at(e)
        self.handle = "lo" if self.dual and abs(t - self.lo) < abs(t - self.hi) else "hi"
        self.mouseMoveEvent(e)

    def mouseMoveEvent(self, e):
        t = self.at(e)
        QToolTip.showText(e.globalPosition().toPoint(), wall(t), self)
        if self.handle:
            if self.handle == "lo":
                self.lo = min(t, self.hi - 1)
            else:
                self.hi = max(self.lo + int(self.dual), t)
            self.update()
            self.changed.emit(self.lo, self.hi)

    def mouseReleaseEvent(self, e):
        self.handle = None
        self.committed.emit()
