"""生成「交接用」完整源码压缩包 —— 解压即可编译部署。

与 tools/make_zip.py 的区别:
  make_zip.py  打的是 dist\\DvrMangerTool (可直接运行的发布产物)
  make_src_zip 打的是**可编译的源码工程**, 含 FFmpeg 与 MinGW 工具链,
               接手方解压后只需装 Python 依赖 (setup.bat) 即可 run / build。

用法 (在项目根目录执行):
    python tools/make_src_zip.py
产出:
    DvrMangerTool_src_<日期>.zip
"""
from __future__ import annotations

import datetime
import os
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 必须打进包里的目录/文件 (相对项目根)
INCLUDE_ALWAYS = [
    "cooclient",
    "native",
    "tests",
    "tools",
    "third_party",       # 项目自带 FFmpeg
    ".toolchain",        # 自带 MinGW, 编译 bridge.exe 用
    "main.py",
    "run.bat",
    "setup.bat",
    "build.bat",
    "requirements.txt",
    "app.ico",
    "rthook_tempdir.py",
    "CooClient.spec",
    "CooClient_static.spec",
    ".gitignore",
    "README.md",
    "CHANGELOG.md",
    "HANDOVER.md",
    "docs",
    "CPP_GUIDE.md",
    "PERFORMANCE.md",
    ".baseline",
]

# 无论在哪都不要打进去的东西
EXCLUDE_DIRS = {
    "dist", "build_dir", "build_static", "build_tmp", "__pycache__",
    ".venv", "venv", "snapshots", ".vscode", ".git", ".idea", "_tmp", ".ctmp",
}
EXCLUDE_SUFFIX = (".pyc", ".pyo", ".obj", ".log", ".zip", ".bak")
EXCLUDE_DIR_PREFIX = ("_MEI", "_probe")


def _skip_dir(name: str) -> bool:
    if name in EXCLUDE_DIRS:
        return True
    return any(name.startswith(p) for p in EXCLUDE_DIR_PREFIX)


def main() -> None:
    stamp = datetime.date.today().strftime("%Y%m%d")
    zip_path = os.path.join(ROOT, f"DvrMangerTool_src_{stamp}.zip")

    missing = [p for p in INCLUDE_ALWAYS if not os.path.exists(os.path.join(ROOT, p))]
    if missing:
        print("[WARN] 以下项不存在, 将跳过:")
        for m in missing:
            print("   -", m)

    count = 0
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for item in INCLUDE_ALWAYS:
            src = os.path.join(ROOT, item)
            if not os.path.exists(src):
                continue
            if os.path.isfile(src):
                z.write(src, item)
                count += 1
                continue
            for base, dirs, files in os.walk(src):
                dirs[:] = [d for d in dirs if not _skip_dir(d)]
                for f in files:
                    if f.endswith(EXCLUDE_SUFFIX):
                        continue
                    full = os.path.join(base, f)
                    rel = os.path.relpath(full, ROOT)
                    z.write(full, rel)
                    count += 1

    mb = os.path.getsize(zip_path) / 1024 / 1024
    print(f"已生成 {zip_path}")
    print(f"  文件数 {count}, 压缩后 {mb:.0f} MB")
    print("  接手方解压后: 先 setup.bat 装 Python 依赖, 再 run.bat 运行 / build.bat 打包")


if __name__ == "__main__":
    main()
