"""UI 集成测试 (事件循环): 验证新上位机界面 + 多分格 + 渲染。

注: 原 start_demo() 已移除, 此处直接用 DeviceSimulator 启动内置模拟器,
等价于删掉的「演示设备」入口, 仅用于无硬件环境下的集成自测。
"""
import sys
from time import monotonic
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from cooclient.ui.main_window import MainWindow
from cooclient.simulator import DeviceSimulator
from cooclient import discovery


def main() -> None:
    app = QApplication([])
    w = MainWindow()
    w._switch_nav(0)
    w.port_edit.setText("15940")
    w.show()

    results = {}

    sim = None

    def step1_start_sim():
        nonlocal sim
        print("[1] 启动内置模拟器 (多通道)...")
        port = 15940
        sim = DeviceSimulator(port=port)
        sim.start()
        rec = discovery.add_manual("127.0.0.1", port)
        dev = w._add_device_and_get("127.0.0.1", rec.get("devid") or "", port)
        w.current = dev
        w.video_grid.set_layout(4, manual=True)
        results["started"] = monotonic()
        stream_type = 0
        for idx in range(4):
            QTimer.singleShot(idx * 350,
                              lambda i=idx: w.video_grid.start_preview_on(
                                  i, dev, i + 1, stream_type, w.ffmpeg))

    def step2_check_preview():
        grid = w.video_grid
        elapsed = monotonic() - results["started"]
        if elapsed < 15 and not all(c.video.resolution for c in grid.cells):
            QTimer.singleShot(200, step2_check_preview)
            return
        print(f"  四路检查耗时 (含错开启动): {elapsed:.2f}s")
        rendering = 0
        for i, cell in enumerate(grid.cells):
            pix = cell.video.pixmap()
            has_frame = (not pix.isNull()) if pix is not None else False
            res = cell.video.resolution
            playing = cell.is_playing
            label = cell.channel_info
            status = "✓ 有画面" if has_frame else "○ 无画面"
            print(f"  Cell {i}: {status} | playing={playing} "
                  f"res={res} | label={label}")
            if has_frame:
                rendering += 1

        results["rendering_cells"] = rendering
        results["layout"] = grid.current_layout
        results["total_cells"] = len(grid.cells)

        # 分格切换测试
        layouts = []
        for n in [1, 9, 16, 4]:
            grid.set_layout(n)
            layouts.append(len(grid.cells))
            print(f"  切换 {n} 分格: OK ({len(grid.cells)} cells)")

        results["switch_ok"] = layouts == [1, 9, 16, 4]
        w.stop_all_preview()
        if sim is not None:
            sim.stop()
        results["OK"] = rendering == 4 and results["switch_ok"]
        app.quit()

    QTimer.singleShot(1000, step1_start_sim)
    QTimer.singleShot(2500, step2_check_preview)

    app.exec()

    print("\n=== 结果 ===")
    for k, v in results.items():
        print(f"  {k}: {v}")

    assert results.get("OK"), "四个画面均应渲染成功, 且分格数应与选择一致"
    print("全部通过 ✅")


if __name__ == "__main__":
    main()
