#!/usr/bin/env bash
# 컨테이너마다 첫 시작에 고유 호스트 키를 만들고, 넘겨받은 공개키로만 node 계정 SSH를 허용한다.
set -euo pipefail
ls /etc/ssh/ssh_host_*_key >/dev/null 2>&1 || ssh-keygen -A
if [ -n "${ORCA_SSH_PUBLIC_KEY:-}" ]; then
  install -d -m 700 -o node -g node /home/node/.ssh
  printf '%s\n' "$ORCA_SSH_PUBLIC_KEY" > /home/node/.ssh/authorized_keys
  chown node:node /home/node/.ssh/authorized_keys
  chmod 600 /home/node/.ssh/authorized_keys
fi
exec /usr/sbin/sshd -D -e
