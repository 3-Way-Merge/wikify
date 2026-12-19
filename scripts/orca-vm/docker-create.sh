#!/usr/bin/env bash
# 워크스페이스마다 인증 이미지에서 컨테이너 하나를 띄우고 Orca가 붙을 SSH 접속 정보를 stdout JSON으로 낸다.
# stdout은 결과 JSON 전용이고 진행 · 오류는 stderr로 보낸다.
set -euo pipefail
dir="$(cd "$(dirname "$0")" && pwd)"
state="$dir/docker-state.json"
image=$(jq -r .image "$state")
repo_url=$(jq -r .repoUrl "$state")
repo_ref=$(jq -r .repoRef "$state")
project_root=$(jq -r .projectRoot "$state")
user=$(jq -r .sshUser "$state")

docker image inspect "$image" >/dev/null 2>&1 ||
  { echo "인증 이미지 $image 가 없습니다. scripts/orca-vm/docker-auth.sh start 후 commit을 먼저 실행하세요" >&2; exit 1; }

key="$dir/.ssh/id_ed25519"
[ -f "$key" ] || { mkdir -p "$dir/.ssh"; ssh-keygen -q -t ed25519 -N '' -C orca-wikify-docker -f "$key"; }

# 같은 인스턴스로 다시 불려도 컨테이너를 하나만 쓴다 (시간 초과 후 재시도 대비)
name="orca-wikify-$(printf '%s' "${ORCA_VM_INSTANCE_ID:?ORCA_VM_INSTANCE_ID가 없습니다}" | tr -c 'a-zA-Z0-9_.-' '-' | cut -c1-48)"
if ! docker container inspect "$name" >/dev/null 2>&1; then
  docker run -d --name "$name" -p 127.0.0.1::22 -e "ORCA_SSH_PUBLIC_KEY=$(cat "$key.pub")" "$image" >/dev/null
fi
trap 'docker logs "$name" >&2 2>&1 || true; docker rm -f "$name" >/dev/null 2>&1 || true' ERR
docker start "$name" >/dev/null

port=$(docker port "$name" 22/tcp | awk -F: 'NR==1{print $NF}')
host_key=
for _ in $(seq 1 30); do
  host_key=$(docker exec "$name" cat /etc/ssh/ssh_host_ed25519_key.pub 2>/dev/null | awk '{print $1" "$2}') && [ -n "$host_key" ] && break
  sleep 1
done
[ -n "$host_key" ] || { echo "컨테이너 SSH 호스트 키를 읽지 못했습니다" >&2; false; }

# docker exec로 읽은 호스트 키만 이 포트에 대해 신뢰한다 (포트가 재사용되면 이전 항목만 교체)
known_hosts="$HOME/.ssh/known_hosts"
mkdir -p "$HOME/.ssh"
touch "$known_hosts"
ssh-keygen -R "[127.0.0.1]:$port" -f "$known_hosts" >/dev/null 2>&1 || true
printf '[127.0.0.1]:%s %s\n' "$port" "$host_key" >> "$known_hosts"

# 저장소는 이미지에 굳힌 gh 자격 증명으로 받는다
docker exec -u node -e GIT_TERMINAL_PROMPT=0 "$name" bash -lc "$(printf \
  'set -e; [ -d %q/.git ] || git clone --quiet %q %q; cd %q && git fetch --quiet origin %q' \
  "$project_root" "$repo_url" "$project_root" "$project_root" "$repo_ref")" >&2

ssh -i "$key" -p "$port" -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes \
  "$user@127.0.0.1" "test -d $(printf %q "$project_root")/.git" >&2

jq -n --arg name "$name" --arg port "$port" --arg user "$user" --arg key "$key" --arg root "$project_root" '{
  schemaVersion: 1,
  connection: {
    type: "ssh",
    projectRoot: $root,
    target: { label: $name, host: "127.0.0.1", port: ($port | tonumber), username: $user,
              identityFile: $key, identitiesOnly: true }
  },
  userData: { provider: "docker", resourceId: $name }
}'
