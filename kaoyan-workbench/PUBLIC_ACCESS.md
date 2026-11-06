# 公网 HTTPS 访问（2026-11-06 更新）

现在直接打开：

**https://forgotten-district-suggests-strong.trycloudflare.com/**

电脑和手机使用同一网址，不需要SSH端口转发、Tailscale或其他客户端。用户名为 `admin`，密码仍为原来的密码；本次没有修改或输出密码。iPhone可在Safari的分享菜单选择“添加到主屏幕”，Windows可收藏网址。

当前已启用 Secure 登录Cookie；请使用HTTPS网址登录。本机HTTP入口保留用于运维健康检查，不再作为浏览器登录入口。

## 实际入口

Cloudflare Quick Tunnel → 服务器 `127.0.0.1:18070` → 现有FastAPI网站 → 原SQLite与附件目录。

- 学习数据仍存储在原服务器，数据目录和自动备份策略不变。
- Cloudflare作为公网HTTPS反向代理，转发网页和登录请求；网站自身仍要求密码认证。
- 隧道由systemd管理，开机启动、异常自动重启。用户无需保持SSH窗口打开。
- 应用和隧道管理接口只监听回环地址，没有开放数据库目录或额外服务器入站端口。
- 这是临时网址：隧道进程或服务器重启后网址可能变化。网站应用单独重启时隧道保持运行。数据不会因为网址变化丢失。
- Quick Tunnel是临时访问方案，不保证长期可用性；长期固定网址需要自有域名及命名隧道等配置。[Cloudflare官方说明](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)

## 运维命令

```bash
sudo systemctl status kaoyan-public-tunnel --no-pager
sudo journalctl -u kaoyan-public-tunnel -n 60 --no-pager
sudo systemctl stop kaoyan-public-tunnel
sudo systemctl start kaoyan-public-tunnel
```

停止隧道会关闭公网访问，不删除数据。重启隧道可能改变网址。查看当前服务这一次启动生成的网址：

```bash
python3 /home/ubuntu/kaoyan-site/kaoyan_workbench/public_url.py
```

单元文件：`/etc/systemd/system/kaoyan-public-tunnel.service`。程序复用已有的 `/usr/local/bin/cloudflared` 2026.10.7；已按官方发布的SHA256核对。

## 直连HTTPS尝试结果

临时直连域名 `kaoyan-82-156-243-249.sslip.io` 已解析，但外部证书验证遇到云厂商拦截页和443连接超时，没有签发成功。因此该域名**不能作为可用访问地址**。

本次安装的Caddy 2.11.9已停止并禁用开机启动，没有继续占用80/443；配置留在 `/etc/caddy/Caddyfile`，便于后续拥有正式域名和合适的云侧访问条件后配置。没有修改现有SSH、主机防火墙或云安全组。

## 验收

公网首页200、无登录数据接口401、数据库和.env路径404。桌面与手机尺寸浏览器检查可信HTTPS证书与登录页；使用本机签发的短期认证会话验证工作台和经公网的任务新增、读取、删除，保留原密码。短期会话未输出或保存到交付文件。测试记录已删除。

原部署文档记录的是“仅本机访问”阶段；当前访问方式以本文件为准，原数据库路径、备份及恢复方法仍适用。
