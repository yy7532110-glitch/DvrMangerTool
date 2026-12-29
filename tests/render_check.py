"""确定性渲染测试: 真正运行事件循环, 确认帧被派发到 VideoWidget 并生成有效 pixmap。

注: 原 start_demo() 已移除, 此处直接用 DeviceSimulator 启动内置模拟器,
等价于删掉的「演示设备」入口, 仅用于无硬件环境下的渲染自测。
"""
import sys
import time
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from cooclient.ui.main_window import MainWindow
from cooclient.simulator import DeviceSimulator
from cooclient import discovery


def main() -> None:
    app = QApplication([])
    w = MainWindow()
    w._switch_nav(0)
    w.show()
    port = 15925
    w.port_edit.setText(str(port))

    # 启动内置模拟器 (替代已移除的 start_demo)
    sim = DeviceSimulator(port=port)
    sim.start()
    rec = discovery.add_manual("127.0.0.1", port)
    dev = w._add_device_and_get("127.0.0.1", rec.get("devid") or "", port)
    w.current = dev
    w.video_grid.start_preview_on(0, dev, 1, 0, w.ffmpeg)

    cell = w.video_grid.cells[0]
    state = {"frames": 0, "set_calls": 0}
    orig_set = cell.video.set_frame

    def counting_set(data, ww, hh):
        state["set_calls"] += 1
        orig_set(data, ww, hh)

    cell.video.set_frame = counting_set

    def finish():
        pix = cell.video.pixmap()
        null = (pix is None or pix.isNull())
        print("set_frame calls :", state["set_calls"])
        print("pixmap isNull   :", null)
        if not null:
            print("pixmap size     :", pix.width(), "x", pix.height())
        print("video.resolution:", cell.video.resolution)
        print("status          :", w.statusBar().currentMessage())
        w.stop_all_preview()
        sim.stop()
        app.quit()

    QTimer.singleShot(6000, finish)
    app.exec()
    print("DONE")


if __name__ == "__main__":
    main()
