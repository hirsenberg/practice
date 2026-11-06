#!/usr/bin/env python3
"""Interactive, never prints or stores the plaintext password."""
import getpass, hashlib, os, secrets
from pathlib import Path
root=Path(__file__).resolve().parent
folder=Path(os.environ.get('DATA_DIR',str(root/'data')))
a=getpass.getpass('新密码（至少12字符）: ');b=getpass.getpass('再次输入: ')
if a!=b or len(a)<12:raise SystemExit('密码不一致或长度不足，未作修改')
os.umask(0o077);folder.mkdir(parents=True,exist_ok=True)
salt=secrets.token_hex(16);digest=hashlib.scrypt(a.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex()
tmp=folder/'.password_hash.tmp';tmp.write_text(f'scrypt${salt}${digest}');tmp.chmod(0o600);tmp.replace(folder/'.password_hash')
print('密码已更新，旧会话已失效。')
