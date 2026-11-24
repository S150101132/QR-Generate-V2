#!/usr/bin/env bash
# Remove everything install.sh added. Existing nginx sites are not touched.
# Usage: sudo bash uninstall.sh
set -euo pipefail
NAME="qr-receiver"
[ "$(id -u)" -eq 0 ] || { echo "请用 root 运行：sudo bash uninstall.sh" >&2; exit 1; }

if [ -f "/etc/nginx/conf.d/${NAME}.conf" ]; then
  rm -f "/etc/nginx/conf.d/${NAME}.conf"
  if nginx -t; then systemctl reload nginx || true; fi
  echo "已删除 nginx 配置 /etc/nginx/conf.d/${NAME}.conf"
fi
if [ -f "/etc/systemd/system/${NAME}.service" ]; then
  systemctl disable --now "$NAME" 2>/dev/null || true
  rm -f "/etc/systemd/system/${NAME}.service"
  systemctl daemon-reload
  echo "已删除 systemd 服务 ${NAME}"
fi
rm -rf "/usr/share/nginx/${NAME}" "/etc/${NAME}"
echo "已删除网页文件。防火墙端口如曾手工开放，需要时自行关闭。"
