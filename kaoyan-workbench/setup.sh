#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
if [ -e .env ]; then
  echo '.env 已存在，保留配置。修改密码请运行 python3 password_reset.py'
  exit 0
fi
mkdir -p data/uploads
python3 - <<'PY'
import secrets
from pathlib import Path
Path('.env').write_text('ADMIN_USERNAME=admin\nSECRET_KEY='+secrets.token_hex(32)+'\nSITE_ADDRESS=:80\nHOST_BIND=127.0.0.1\nCOOKIE_SECURE=false\nTIMEZONE=Asia/Shanghai\nEXAM_DAY=2026-12-19\n')
Path('.env').chmod(0o600)
PY
python3 password_reset.py
printf '本机私有配置已生成。原生部署请参照 DEPLOYMENT.md。\n'
