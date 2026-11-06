#!/usr/bin/env python3
import re, subprocess
unit='kaoyan-public-tunnel.service'
invocation=subprocess.check_output(['systemctl','show',unit,'--property=InvocationID','--value'],text=True).strip()
if not invocation:raise SystemExit('隧道尚未运行')
logs=subprocess.check_output(['journalctl','_SYSTEMD_INVOCATION_ID='+invocation,'-o','cat','--no-pager'],text=True)
urls=re.findall(r'https://[a-z0-9-]+\.trycloudflare\.com',logs)
if not urls:raise SystemExit('正在创建公网网址，请稍后再试')
print(urls[-1])
