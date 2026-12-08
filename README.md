# QR-Generate-V2

离线 / 单向扫码文本与小文件传输工具，包含 Windows 桌面生成端、命令行生成工具、纯静态 Web 接收端以及 Linux 离线部署包。

## 核心特性

- **QRD2 协议**：采用 Brotli-11 压缩（不可压缩时自动回退明文）+ RFC 9285 Base45 全 Alphanumeric 字符集 + 分片 CRC20 + 整批 CRC32 校验，仅在首片头携带文件名与元数据；接收端支持乱序扫描与 Caps Lock 大小写自动纠偏。
- **Windows 桌面生成端**：严格按物理像素整数倍渲染二维码预览（零缩放模糊），支持按 QR Version 控制密度（V10–V35，默认 V25 EC-M）、文件拖拽上传（< 200 KB）、听扫码声自动翻页，并内置 Zebra DS4608 扫码枪优化引导与原厂配置条码。
- **纯静态 Web 接收端与离线部署**：`web/` 目录完全本地离线运行（内置纯 JS `brotli.js` 解码器，不连接外网），可通过 `deploy/build_linux_package.py` 生成 Linux 离线部署包。

## 目录结构

- `qrgen/`：核心编码与分片协议（`core.py`）、Windows 桌面 GUI（`gui.py`）、扫码声检测（`beep.py`）及图标/条码资源（`assets/`）
- `web/`：纯静态网页接收端（`index.html`、`style.css`、`app.js`、`brotli.js`）
- `deploy/`：Linux 离线部署打包脚本与安装配置（`build_linux_package.py`、`linux/`）
- `tests/`：单元测试与 QRD2 互操作/故障注入测试
- `generate_qr.py`：命令行批量生成工具
- `app_main.py`：Windows GUI 启动入口
- `README-Windows.md`：Windows 端详细使用、运行与打包说明

## 快速开始

### Windows 桌面端与打包

详细操作请参见 [README-Windows.md](./README-Windows.md)：

- 从源码运行：双击 `start_windows.bat`
- 打包独立 EXE：双击 `build_windows.bat`（输出位于 `dist\QRGenerator.exe`）

### 命令行生成（CLI）

```powershell
.\.venv-windows\Scripts\python.exe generate_qr.py -f <file>
```

### Web 接收端与 Linux 离线打包

直接打开 `web/index.html`，或本地启动静态服务测试：

```powershell
.\.venv-windows\Scripts\python.exe -m http.server 8123 --directory web
```

构建 Linux 离线部署包：

```powershell
.\.venv-windows\Scripts\python.exe deploy\build_linux_package.py
```

### 运行测试

```powershell
.\.venv-windows\Scripts\python.exe -m unittest discover -s tests -v
```
