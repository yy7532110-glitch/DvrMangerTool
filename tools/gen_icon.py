"""生成应用图标 app.ico (监控/上位机 风格)。

运行: python tools/gen_icon.py
依赖: Pillow
输出: 项目根目录 app.ico
"""

from __future__ import annotations

import os

from PIL import Image, ImageDraw

SIZE = 256
ACCENT = (46, 196, 214, 255)      # 青色 (实时视频)
BODY = (22, 50, 79, 255)          # 深蓝 (设备机身)
BODY_DARK = (14, 30, 48, 255)     # 屏幕
STAND = (22, 50, 79, 255)
ONLINE = (61, 214, 140, 255)      # 在线绿点


def rounded(draw, box, radius, fill):
    draw.rounded_rectangle(box, radius=radius, fill=fill)


def build() -> Image.Image:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # 显示器机身
    rounded(d, [16, 26, 240, 198], 26, BODY)
    # 屏幕
    rounded(d, [30, 40, 226, 168], 16, BODY_DARK)

    # 播放三角 (实时画面)
    d.polygon([(98, 86), (98, 150), (162, 118)], fill=ACCENT)

    # 支架与底座
    d.rectangle([104, 198, 152, 212], fill=STAND)
    rounded(d, [86, 212, 170, 226], 7, STAND)

    # 在线状态点
    d.ellipse([206, 38, 224, 56], fill=ONLINE)
    return img


def main() -> None:
    here = os.path.dirname(os.path.abspath(__file__))
    out = os.path.join(here, "..", "app.ico")
    out = os.path.abspath(out)
    img = build()
    # 提供多分辨率, Windows 自动缩放
    img.save(out, sizes=[(256, 256), (128, 128), (64, 64),
                         (48, 48), (32, 32), (16, 16)])
    print("saved", out)


if __name__ == "__main__":
    main()
