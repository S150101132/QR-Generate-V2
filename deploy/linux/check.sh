#!/usr/bin/env bash
# Read-only environment check. Changes nothing. Usage: bash check.sh [port]
PORT="${1:-8080}"
echo "== 系统";      cat /etc/os-release 2>/dev/null | grep -E '^(PRETTY_NAME)=' ; uname -m
echo "== nginx";     command -v nginx >/dev/null && nginx -v 2>&1 || echo "未安装"
echo "== python3";   command -v python3 >/dev/null && python3 --version || echo "未安装"
echo "== systemd";   command -v systemctl >/dev/null && echo "有" || echo "无"
echo "== 端口 ${PORT}"
if command -v ss >/dev/null; then ss -ltnp "sport = :${PORT}" 2>/dev/null | tail -n +2 | grep . || echo "空闲"
else netstat -ltnp 2>/dev/null | grep -E "[:.]${PORT} " || echo "空闲(或无 ss/netstat)"; fi
echo "== 防火墙"
if command -v firewall-cmd >/dev/null; then echo "firewalld: $(firewall-cmd --state 2>&1)"; fi
if command -v ufw >/dev/null; then ufw status 2>/dev/null | head -1; fi
echo "== SELinux";   command -v getenforce >/dev/null && getenforce || echo "无"
echo "== 已安装的 qr-receiver"
cat /etc/qr-receiver/install.env 2>/dev/null || echo "无"
[ -f /etc/systemd/system/qr-receiver.service ] && systemctl is-active qr-receiver 2>/dev/null | sed 's/^/python 服务: /'
command -v curl >/dev/null && { curl -s -o /dev/null -w "本机访问 :${PORT} -> HTTP %{http_code}\n" "http://127.0.0.1:${PORT}/" || true; }
