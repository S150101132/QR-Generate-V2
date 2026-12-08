#!/usr/bin/env bash
# Install the QR receiver web page (static files) on an offline Linux server.
#
# Usage:  sudo bash install.sh [port]        (default port 8080)
#         QR_MODE=python sudo -E bash install.sh 8080   (force a mode)
#
# Mode is chosen automatically:
#   nginx  - nginx is installed: adds its own conf file, never edits existing ones
#   python - no nginx: runs "python3 -m http.server" as a systemd service
# Nothing is downloaded. The firewall is NOT changed; the script prints the
# command to open the port so you can decide.
set -euo pipefail

PORT="${1:-8080}"
MODE="${QR_MODE:-auto}"
NAME="qr-receiver"
WEB_DIR="/usr/share/nginx/${NAME}"
NGINX_CONF="/etc/nginx/conf.d/${NAME}.conf"
UNIT_FILE="/etc/systemd/system/${NAME}.service"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

say()  { printf '\n==> %s\n' "$*"; }
fail() { printf '\n[错误] %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || fail "请用 root 运行：sudo bash install.sh ${PORT}"
[[ "$PORT" =~ ^[0-9]+$ ]] && [ "$PORT" -ge 1 ] && [ "$PORT" -le 65535 ] \
  || fail "端口无效：${PORT}。示例：sudo bash install.sh 8080"

for f in index.html style.css brotli.js app.js; do
  [ -f "${HERE}/html/${f}" ] || fail "缺少 html/${f}。请在解压后的目录里运行本脚本。"
done

# 1. Integrity check (package built on Windows, copied over).
if [ -f "${HERE}/SHA256SUMS" ] && command -v sha256sum >/dev/null; then
  say "校验文件完整性"
  (cd "${HERE}" && sha256sum -c --quiet SHA256SUMS) \
    || fail "SHA256 校验失败：包在传输中损坏，请重新上传 tar.gz。"
  echo "OK"
fi

# 2. Choose mode.
if [ "$MODE" = "auto" ]; then
  if command -v nginx >/dev/null; then MODE=nginx
  elif command -v python3 >/dev/null; then MODE=python
  else fail "服务器上既没有 nginx 也没有 python3。请先装其中之一（离线 rpm/deb），再重新运行。"
  fi
fi
[ "$MODE" = "nginx" ] || [ "$MODE" = "python" ] || fail "QR_MODE 只能是 nginx 或 python"
say "部署方式：${MODE}，端口：${PORT}"

# 3. Port must be free (unless it is our own earlier install).
port_in_use() {
  if command -v ss >/dev/null; then ss -ltnH "sport = :${PORT}" | grep -q .
  elif command -v netstat >/dev/null; then netstat -ltn | awk '{print $4}' | grep -Eq "[:.]${PORT}\$"
  else return 1
  fi
}
already_ours=0
{ [ -f "$NGINX_CONF" ] && grep -q "listen ${PORT};" "$NGINX_CONF"; } && already_ours=1
{ [ -f "$UNIT_FILE" ] && grep -q "http.server ${PORT} " "$UNIT_FILE"; } && already_ours=1
if [ "$already_ours" -eq 0 ] && port_in_use; then
  fail "端口 ${PORT} 已被占用（ss -ltnp | grep :${PORT} 查看是谁）。换一个端口：sudo bash install.sh 8081"
fi

# 4. Copy the page.
say "复制网页文件到 ${WEB_DIR}"
mkdir -p "$WEB_DIR"
install -m 0644 "${HERE}/html/index.html" "${HERE}/html/style.css" "${HERE}/html/brotli.js" "${HERE}/html/app.js" "$WEB_DIR/"
command -v restorecon >/dev/null && restorecon -R "$WEB_DIR" || true

# 5. Serve it.
if [ "$MODE" = "nginx" ]; then
  # Switching from python mode: stop that service first.
  if [ -f "$UNIT_FILE" ]; then systemctl disable --now "$NAME" 2>/dev/null || true; rm -f "$UNIT_FILE"; systemctl daemon-reload; fi
  [ -d /etc/nginx/conf.d ] || fail "没有 /etc/nginx/conf.d 目录，nginx 布局不标准。可改用：QR_MODE=python sudo -E bash install.sh ${PORT}"
  grep -Rqs "conf.d/\*.conf" /etc/nginx/nginx.conf \
    || echo "[提示] /etc/nginx/nginx.conf 里没找到 include conf.d/*.conf，配置可能不生效，安装后看第 7 步的检查结果。"
  say "写入 ${NGINX_CONF}"
  sed "s/__PORT__/${PORT}/; s#__ROOT__#${WEB_DIR}#" "${HERE}/conf/qr-receiver.nginx.conf" > "$NGINX_CONF"
  if ! nginx -t; then
    rm -f "$NGINX_CONF"
    fail "nginx -t 检查失败，已撤销 ${NGINX_CONF}，现有 nginx 未受影响。请把上面的输出发给我。"
  fi
  if systemctl is-active --quiet nginx; then systemctl reload nginx
  else systemctl enable --now nginx
  fi
else
  if [ -f "$NGINX_CONF" ]; then rm -f "$NGINX_CONF"; command -v nginx >/dev/null && nginx -t && systemctl reload nginx || true; fi
  command -v systemctl >/dev/null || fail "没有 systemd，无法注册服务。"
  PY="$(command -v python3)"
  say "注册 systemd 服务 ${NAME}（${PY}）"
  sed "s#__PYTHON__#${PY}#; s/__PORT__/${PORT}/; s#__ROOT__#${WEB_DIR}#" \
    "${HERE}/conf/qr-receiver.service" > "$UNIT_FILE"
  systemctl daemon-reload
  systemctl enable "$NAME" >/dev/null 2>&1
  systemctl restart "$NAME"
fi

# 6. Remember how it was installed (used by uninstall.sh).
mkdir -p /etc/${NAME}
printf 'MODE=%s\nPORT=%s\n' "$MODE" "$PORT" > /etc/${NAME}/install.env

# 7. Check it answers.
say "本机访问检查"
ok=0
for _ in 1 2 3 4 5; do
  if command -v curl >/dev/null; then
    curl -fsS "http://127.0.0.1:${PORT}/" 2>/dev/null | grep -q "二维码接收还原工具" && { ok=1; break; }
  elif command -v wget >/dev/null; then
    wget -qO- "http://127.0.0.1:${PORT}/" 2>/dev/null | grep -q "二维码接收还原工具" && { ok=1; break; }
  else
    ok=2; break
  fi
  sleep 1
done
case "$ok" in
  1) echo "OK：http://127.0.0.1:${PORT}/ 返回了接收页" ;;
  2) echo "[提示] 没有 curl/wget，跳过检查" ;;
  *) fail "本机访问 http://127.0.0.1:${PORT}/ 失败。请运行 bash check.sh 并把输出发给我。" ;;
esac

IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
say "安装完成"
echo "浏览器访问：http://${IP:-<服务器IP>}:${PORT}"
echo
echo "如果其他电脑打不开，多半是防火墙。查看与开放端口（需要时再执行）："
if command -v firewall-cmd >/dev/null && firewall-cmd --state >/dev/null 2>&1; then
  echo "  firewall-cmd --permanent --add-port=${PORT}/tcp && firewall-cmd --reload"
elif command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q "Status: active"; then
  echo "  ufw allow ${PORT}/tcp"
else
  echo "  （未检测到启用的 firewalld/ufw；若仍打不开，检查 iptables 或网络侧 ACL）"
fi
