# 部署记录

## 10.38.33.15（hostname `pobi`，CentOS Linux 8）— 2026-11-24

- 访问地址：`http://10.38.33.15:8090`（SSH 登录用的是 10.38.53.15，同一台机器）
- 方式：python 模式（系统里没有可用的 `nginx` 命令），systemd 服务 `qr-receiver`，开机自启
- 网页文件：`/usr/share/nginx/qr-receiver`；安装信息：`/etc/qr-receiver/install.env`
- 端口：8090。8080 被机器上另一个 nginx（不在 PATH 里，属于别的系统）占用，**不要动它**
- 防火墙：已执行 `firewall-cmd --permanent --add-port=8090/tcp`
- SELinux：Enforcing，安装后没有 AVC 拒绝记录
- Python 3.6.8（http.server 是单线程，供少量用户使用足够）

更新：本机运行 `deploy\build_linux_package.py`，上传新包、解压，执行 `bash install.sh 8090`。
卸载/回滚：`bash uninstall.sh`，再执行 `firewall-cmd --permanent --remove-port=8090/tcp && firewall-cmd --reload`。
