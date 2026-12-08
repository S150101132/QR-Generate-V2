二维码接收页 · Linux 离线部署包
================================

内容
  html/            接收页（index.html / style.css / brotli.js / app.js），纯静态，不连外网
  install.sh       安装：sudo bash install.sh [端口]，默认 8080
  uninstall.sh     卸载：sudo bash uninstall.sh
  check.sh         只读检查环境（不做任何修改）：bash check.sh [端口]
  conf/            nginx 配置模板、systemd 服务模板
  SHA256SUMS       文件校验值，install.sh 会自动校验

部署方式（install.sh 自动选择）
  有 nginx   -> 新增 /etc/nginx/conf.d/qr-receiver.conf，不改现有配置
  没有 nginx -> 用系统自带 python3 起 systemd 服务 qr-receiver
  网页文件统一放在 /usr/share/nginx/qr-receiver
  防火墙不自动修改，安装结束时会打印开放端口的命令

步骤
  1. 上传：scp qr-receiver-web-linux-*.tar.gz <用户>@<服务器>:/tmp/
  2. 解压：cd /tmp && tar xzf qr-receiver-web-linux-*.tar.gz && cd qr-receiver-web-linux
  3. 检查：bash check.sh 8080
  4. 安装：sudo bash install.sh 8080
  5. 访问：http://<服务器IP>:8080

更新网页：上传新包，解压后再次运行 sudo bash install.sh <同一端口>。
回滚/卸载：sudo bash uninstall.sh

浏览器要求：Chrome / Edge 103+，Firefox 113+。
