# Windows 使用说明

## 直接运行

双击 `dist\QRGenerator.exe`。该程序已包含 Python 和依赖，无需另外安装。

输入或粘贴文本，点击“生成二维码”，然后使用“保存到文件…”导出 PNG 和 PDF。
每张字符数（默认 750）、纠错等级、压缩方式在“设置”菜单，二维码显示大小在“视图”菜单。
也可上传小于 200 KB 的文件：点“上传文件…”，或直接把文件拖到窗口里。支持 Ctrl+C / Ctrl+V / Ctrl+A，右键打开编辑菜单。

两种编码方式：

- **输入框里的文本**（粘贴、输入或“从文件导入文本”）默认按纯文本生成：不压缩、不编码。
  在另一台电脑打开记事本，用扫码枪按顺序扫描每一张，文字就直接输入进去。
  内容较长时会分成多张，每张最多约 750 个英文字符（按 UTF-8 字节计，中文约 250 字）。
  换行默认写成 CR。扫码枪（Zebra DS4608，USB HID 键盘模式）出厂时用 Alt+小键盘码（Keypad Emulation）
  输入控制字符，记事本/Notepad++ 收到的不是回车键，整段会变成一行。
  **扫码枪需要一次性设置**（设置保存在扫码枪里，换电脑也有效），扫说明书 `reference\ds4608-prg-en.pdf` 里的：
  1. 第 75 页 **Disable Keypad Emulation**
  2. 第 77 页 **Enable Function Key Mapping**

  之后 CR 会被输入为回车键（已用按键记录实测确认）。不要用 CRLF/LF：LF 是 Ctrl+J，在 Notepad++ 里是“合并行”。
  扫码前把输入法切换到英文，否则中文输入法会拦截扫进来的字母。
  用 Notepad++ 接收时要关闭自动完成（设置 → 首选项 → 自动完成 → 取消“所有输入均启用自动完成”），
  否则自动完成弹窗会吃掉回车：行尾的换行消失，还可能被补全出多余的字母（如 `-c` 变成 `-cd`）。
  Windows 自带的记事本没有这个问题。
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
