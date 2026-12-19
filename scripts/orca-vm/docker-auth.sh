#!/usr/bin/env bash
# 인증 이미지 만들기(손으로 한 번). start: 기본 이미지를 빌드하고 로그인용 컨테이너를 띄운다.
# 사용자가 안내된 명령으로 로그인한 뒤 commit: 로그인을 확인하고 인증 이미지로 굳힌다.
set -euo pipefail
cd "$(dirname "$0")"
base=$(jq -r .baseImage docker-state.json)
image=$(jq -r .image docker-state.json)
name=wikify-orca-auth-build

case "${1:-}" in
start)
  docker build -t "$base" . >&2
  docker rm -f "$name" >/dev/null 2>&1 || true
  docker run -d --name "$name" --entrypoint sleep "$base" infinity >/dev/null
  cat >&2 <<EOF
다음을 터미널에서 실행해 로그인한 뒤 '$0 commit'을 실행하세요:
  docker exec -it -u node $name bash -l
    gh auth login --git-protocol https --web
    claude            # /login 후 종료
    codex login --device-auth
    agy login --no-browser
    opencode auth login
EOF
  ;;
commit)
  as_node() { docker exec -u node "$name" bash -lc "$1"; }
  # 로그인하지 않은 이미지를 굳히지 않는다: 종료 코드로 확인 (opencode는 로그인 없이도 0이라 문구로 확인)
  as_node 'gh auth status' >&2
  as_node 'claude auth status >/dev/null' || { echo "claude 로그인이 안 되어 있습니다" >&2; exit 1; }
  as_node 'codex login status' >&2
  as_node 'agy login --status' >&2
  as_node '! opencode auth list 2>&1 | grep -q "No authenticated"' || { echo "opencode 로그인이 안 되어 있습니다" >&2; exit 1; }
  as_node 'gh auth setup-git'
  # 에이전트 커밋용 작성자는 이 Mac의 git 설정을 따른다 (로컬 이미지에만 남는다)
  as_node "git config --global user.name $(printf %q "$(git config user.name)") && git config --global user.email $(printf %q "$(git config user.email)")"
  # 호스트 키·SSH 키·셸 기록·Orca 런타임 데이터는 워크스페이스끼리 공유되면 안 된다
  docker exec "$name" bash -c 'rm -f /etc/ssh/ssh_host_* /home/node/.ssh/authorized_keys /home/node/.bash_history /root/.bash_history; rm -rf /home/node/.config/orca'
  docker commit --change='ENTRYPOINT ["/usr/local/bin/orca-docker-ssh-entrypoint"]' --change='CMD []' "$name" "$image" >&2
  docker rm -f "$name" >/dev/null
  docker image inspect "$image" --format '{{json .Config.Entrypoint}}'
  ;;
*)
  echo "사용법: $0 start|commit" >&2
  exit 2
  ;;
esac
