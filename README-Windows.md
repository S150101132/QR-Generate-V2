# Windows 使用说明

## 直接运行

双击 `dist\QRGenerator.exe`。该程序已包含 Python 和依赖，无需另外安装。

输入或粘贴文本，点击“生成二维码”，然后使用“保存到文件…”导出 PNG 和 PDF。
也可上传小于 200 KB 的文件。Windows 使用 Ctrl+C / Ctrl+V / Ctrl+A，右键打开编辑菜单。

二维码使用本项目的 QRD1 分片压缩协议；还原文本或文件请使用配套的 `web\index.html` 接收页面。

## 从源码运行

安装 Python 3.10 或更新版本（包含 Tcl/Tk 和 pip），然后双击 `start_windows.bat`。
首次启动会创建 `.venv-windows` 并联网安装依赖，之后直接使用该环境启动。
原来的 `venv` 是 macOS 环境，不能在 Windows 使用；Windows 脚本不再使用它。

## 重新打包

双击 `build_windows.bat`，完成后程序位于 `dist\QRGenerator.exe`。
更新源码后需要重新打包才会更新 EXE。脚本支持目录名称包含空格。
`setup.py` 仅供原来的 macOS py2app 打包使用，Windows 不运行它。

## 验证

在项目目录执行：

```powershell
.\.venv-windows\Scripts\python.exe -m unittest discover -s tests -v
```

若启动失败，可运行 `start_windows.bat` 查看具体错误。
