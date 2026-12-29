"""Local replay workspace. Only explicit user actions start disk I/O."""

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QLabel, QMenu, QPushButton, QStackedWidget, QWidget

from ..network_replay import ReplayCache
from .playback_panel import OnlineQuery
from .replay_export import Export
from .replay_player import Player
from .replay_query import Query
from .replay_widgets import STYLE, box, button, icon, label


class DiskPanel(QStackedWidget):
    status_text = Signal(str)
    changed = Signal()
    toast = Signal(str)

    def __init__(self, parent=None, *, online=False):
        super().__init__(parent)
        self.setStyleSheet(STYLE)
        self.setContentsMargins(8, 8, 8, 8)
        self.cache = ReplayCache() if online else None
        self.query = OnlineQuery(self.cache) if online else Query()
        self.player = Player()
        self.export = Export()
        self.player.cache = self.export.cache = self.cache
        for page in (self.query, self.player, self.export):
            self.addWidget(page)
        self.query.play.connect(self.play)
        self.query.export.connect(self.prepare)
        self.query.status.connect(self.status_text)
        self.player.toast.connect(self.toast)
        self.export.toast.connect(self.toast)
        self.export.changed.connect(self.changed)
        self.export.back.connect(self.back)
        self.currentChanged.connect(lambda _: self.changed.emit())

    def play(self, clips):
        clips = [c for c in clips if c.length > 0]
        if not clips:
            self.toast.emit("所选录像没有可播放的时长")
            return
        self.setCurrentWidget(self.player)
        self.player.open(clips)

    def prepare(self, clips):
        if clips and self.export.replace(clips):
            self.show_tasks()

    def show_tasks(self):
        self.player.leave()
        if self.cache:
            self.player.release()
        self.setCurrentWidget(self.export)

    def back(self):
        self.player.leave()
        if self.cache:
            self.player.release()
        self.setCurrentWidget(self.query)

    def refresh_map_config(self):
        self.player.map.refresh_config()

    def shutdown(self):
        self.query.cancel.set()
        if self.query.date_token:
            self.query.date_token.set()
        self.player.shutdown()
        self.export.abort()
        if self.cache:
            self.cache.close()


class ModuleButton(QPushButton):
    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Down, Qt.Key_Up):
            self.click()
        else:
            super().keyPressEvent(e)


class Navigation(QWidget):
    selected = Signal(int)
    modules = (
        ("实时预览", "查看设备实时视频", "live"),
        ("在线回放", "检索和回放远程录像", "play"),
        ("本地回放", "查看录像盘和本地文件", "local"),
    )

    def __init__(self, parent):
        super().__init__(parent)
        self.setStyleSheet(
            STYLE
            + """
        QWidget#brand {background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #141a21,stop:1 #0f141a)}
        QWidget#nav {background:#111720;border-bottom:1px solid #232f3d}
        QPushButton#module {background:#1f2935;font-weight:600;font-size:14px;min-height:32px}
        QPushButton#module:hover {background:#273443}
        """
        )
        self.messages = []
        root = box(self, True, gap=0)
        brand = QWidget()
        brand.setObjectName("brand")
        brand.setFixedHeight(34)
        root.addWidget(brand)
        row = box(brand)
        row.setContentsMargins(14, 0, 14, 0)
        label(row).setPixmap(parent.windowIcon().pixmap(21, 21))
        label(row, "DvrMangerTool", "heading")
        label(row, "  车载 DVR 录像管理", "mut")
        row.addStretch()
        nav = QWidget()
        nav.setObjectName("nav")
        nav.setFixedHeight(46)
        root.addWidget(nav)
        row = box(nav)
        row.setContentsMargins(14, 0, 14, 0)
        self.module = ModuleButton()
        self.module.setObjectName("module")
        self.module.clicked.connect(self.open_menu)
        row.addWidget(self.module)
        self.menu = QMenu(self)
        for i, (name, desc, img) in enumerate(self.modules):
            action = self.menu.addAction(icon(img), name + "    " + desc)
            action.triggered.connect(lambda _, idx=i: self.selected.emit(idx))
        self.back = button(row, "‹  返回查询", lambda: self.disk.back())
        self.segment = button(
            row,
            "导出本时段",
            lambda: self.disk.prepare(self.disk.player.group.clips),
            image="export",
        )
        row.addStretch()
        self.context = label(row, "", "mut")
        self.tasks = button(row, "", lambda: self.disk.show_tasks(), "chip")
        self.setFixedHeight(80)

    def bind(self, disk, online):
        self.panels = {1: online, 2: disk}
        for panel in self.panels.values():
            panel.changed.connect(self.refresh)
            panel.toast.connect(self.notify)
        self.set_module(2)

    def open_menu(self):
        self.menu.popup(self.module.mapToGlobal(self.module.rect().bottomLeft()))
        self.menu.setActiveAction(self.menu.actions()[self.index])

    def set_module(self, index):
        self.index = index
        self.disk = self.panels.get(index, self.panels[2])
        for i, action in enumerate(self.menu.actions()):
            name, desc, img = self.modules[i]
            action.setText(f"{name}    {desc}    " + ("✓" if i == index else ""))
        self.refresh()

    def refresh(self):
        local = self.index in self.panels
        page = self.disk.currentIndex()
        export = self.disk.export
        n = len(export.tasks)
        active = export.current is not None
        name, _, img = self.modules[self.index]
        self.module.setIcon(icon(img, "#4aa3ff"))
        badge = f"   {export.percent}%" if not local and n else ""
        self.module.setText(f"  {name}   ▾{badge}")
        self.context.setText(name + " · " + ("查询", "播放", "导出")[page] if local else "")
        self.back.setVisible(local and page != 0)
        self.segment.setVisible(local and page == 1)
        self.tasks.setVisible(local and page != 2 and n > 0)
        self.tasks.setText(
            f"●  导出中 {export.percent}%"
            if active
            else "导出完成"
            if export.complete
            else f"导出任务 {n}"
        )
        self.tasks.setStyleSheet("color:#3fb950" if active or export.complete else "")

    def notify(self, text):
        owner = self.disk.player.video if self.disk.player.full else self.window()
        msg = QLabel(owner)
        msg.setTextFormat(Qt.PlainText)
        msg.setText(text)
        msg.setStyleSheet(
            'background:#1a222d;color:#e6edf3;border:1px solid #33506a;border-left:3px solid #4aa3ff;border-radius:7px;padding:8px 14px;font:12px "Microsoft YaHei UI"'
        )
        msg.setMaximumWidth(owner.width() - 30)
        msg.adjustSize()
        msg.show()
        msg.raise_()
        self.messages.append(msg)
        if len(self.messages) > 3:
            self.dismiss(self.messages[0])
        self.reposition()
        QTimer.singleShot(2800, self, lambda: self.dismiss(msg))

    def dismiss(self, msg):
        if msg in self.messages:
            self.messages.remove(msg)
            msg.deleteLater()
            self.reposition()

    def reposition(self):
        for i, msg in enumerate(self.messages):
            msg.move((msg.parentWidget().width() - msg.width()) // 2, 82 + i * 44)

    def resizeEvent(self, event):
        self.reposition()
