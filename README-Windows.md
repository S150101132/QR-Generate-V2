# Windows 使用说明

## 直接运行

双击 `dist\QRGenerator.exe`。该程序已包含 Python 和依赖，无需另外安装。

输入或粘贴文本，点击“生成二维码”，然后使用“保存到文件…”导出 PNG 和 PDF。
每张字符数（默认 750）、纠错等级、压缩方式在“设置”菜单，二维码显示大小在“视图”菜单。
也可上传小于 200 KB 的文件。支持 Ctrl+C / Ctrl+V / Ctrl+A，右键打开编辑菜单。

两种编码方式：

- **输入框里的文本**（粘贴、输入或“从文件导入文本”）默认按纯文本生成：不压缩、不编码。
  在另一台电脑打开记事本，用扫码枪按顺序扫描每一张，文字就直接输入进去。
  内容较长时会分成多张，每张最多约 750 个英文字符（按 UTF-8 字节计，中文约 250 字）。
  如需压缩，可在“设置 → 文本编码方式”改为 QRD1。
- **上传的文件**使用本项目的 QRD1 分片压缩协议，需用配套的 `web\index.html` 接收页面还原。

## 从源码运行

安装 Python 3.10 或更新版本（包含 Tcl/Tk 和 pip），然后双击 `start_windows.bat`。
首次启动会创建 `.venv-windows` 并联网安装依赖，之后直接使用该环境启动。

## 重新打包

双击 `build_windows.bat`，完成后程序位于 `dist\QRGenerator.exe`。
更新源码后需要重新打包才会更新 EXE。脚本支持目录名称包含空格。

## 验证

在项目目录执行：

```powershell
.\.venv-windows\Scripts\python.exe -m unittest discover -s tests -v
```

若启动失败，可运行 `start_windows.bat` 查看具体错误。
