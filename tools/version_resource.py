"""Use one iteration marker for both Windows distributions."""
import os
import runpy


def version_resource(root):
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo,
        VarStruct, VSVersionInfo,
    )
    version = runpy.run_path(os.path.join(root, "cooclient", "__init__.py"))["__version__"]
    number = tuple(map(int, version.split("."))) + (0,)
    fields = dict(ProductName="DvrMangerTool", FileDescription="DvrMangerTool",
                  OriginalFilename="DvrMangerTool.exe", ProductVersion=version,
                  FileVersion=version)
    return VSVersionInfo(ffi=FixedFileInfo(filevers=number, prodvers=number,
                         mask=63, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
                         kids=[StringFileInfo([StringTable("080404b0", [
                             StringStruct(k, v) for k, v in fields.items()])]),
                             VarFileInfo([VarStruct("Translation", [2052, 1200])])])
