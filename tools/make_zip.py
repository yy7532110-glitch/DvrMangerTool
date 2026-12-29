"""打包 dist/DvrMangerTool 为可分发 zip。

用法 (在项目根目录执行): python tools/make_zip.py
产出: DvrMangerTool_replay_v<版本号>.zip (相对项目根)
前置: 先运行 build.bat 生成 dist/DvrMangerTool
"""
import os
import runpy
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "dist", "DvrMangerTool")
VERSION = runpy.run_path(os.path.join(ROOT, "cooclient", "__init__.py"))["__version__"]
ZIP = os.path.join(ROOT, f"DvrMangerTool_replay_v{VERSION}.zip")


def main() -> None:
    if not os.path.isdir(SRC):
        raise SystemExit(f"[错误] 未找到构建产物: {SRC}\n请先运行 build.bat")
    # 重命名旧 zip, 避免安全删除拦截删除
    if os.path.exists(ZIP):
        os.rename(ZIP, ZIP + ".bak")
    with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED) as z:
        for root, _dirs, files in os.walk(SRC):
            for f in files:
                p = os.path.join(root, f)
                z.write(p, os.path.relpath(p, os.path.dirname(SRC)))
    mb = os.path.getsize(ZIP) // 1024 // 1024
    print(f"已生成 {ZIP} ({mb} MB)")


if __name__ == "__main__":
    main()
