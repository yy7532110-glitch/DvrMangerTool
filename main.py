"""DvrMangerTool 入口。

运行: python main.py   (需先安装依赖: pip install -r requirements.txt)

参数:
  --disk-tab   打开本地回放查询页，等待用户选择检索方式。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from cooclient.ui.main_window import MainWindow


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("DvrMangerTool")
    w = MainWindow()
    w.show()
    if "--disk-tab" in sys.argv[1:]:
        QTimer.singleShot(0, w.open_disk_tab)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
