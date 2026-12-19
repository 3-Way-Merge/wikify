#!/usr/bin/env bash
# Orca가 stdin으로 준 수명 주기 JSON에서 컨테이너를 찾아 지우고, 그 포트의 known_hosts 항목도 정리한다.
set -euo pipefail
payload="$(cat)"
name=$(jq -r '.recipeResult.userData.resourceId // empty' <<<"$payload")
if [ -z "$name" ]; then
  # create가 결과를 내기 전에 끊긴 경우: create와 같은 규칙으로 이름을 만든다
  instance=$(jq -r '.instanceId // empty' <<<"$payload")
  [ -n "$instance" ] || { echo "수명 주기 JSON에 resourceId도 instanceId도 없습니다" >&2; exit 1; }
  name="orca-wikify-$(printf '%s' "$instance" | tr -c 'a-zA-Z0-9_.-' '-' | cut -c1-48)"
fi
docker container inspect "$name" >/dev/null 2>&1 || { echo "$name 은 이미 없습니다" >&2; exit 0; }

port=$(docker port "$name" 22/tcp 2>/dev/null | awk -F: 'NR==1{print $NF}')
host_key=$(docker exec "$name" cat /etc/ssh/ssh_host_ed25519_key.pub 2>/dev/null | awk '{print $1" "$2}' || true)
docker rm -f "$name" >/dev/null
# 이 컨테이너의 키와 일치할 때만 지운다 (다른 워크스페이스가 포트를 이어받았을 수 있다)
if [ -n "$port" ] && [ -n "$host_key" ] && grep -qxF "[127.0.0.1]:$port $host_key" "$HOME/.ssh/known_hosts" 2>/dev/null; then
  ssh-keygen -R "[127.0.0.1]:$port" -f "$HOME/.ssh/known_hosts" >/dev/null 2>&1
fi
echo "$name 을 지웠습니다" >&2
