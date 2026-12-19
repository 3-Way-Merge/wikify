# Orca per-workspace 환경의 기본 이미지. 로그인 전 상태이고, docker-auth.sh가 로그인을 굳혀 인증 이미지를 만든다.
# node:22 + Debian bookworm의 python3.11 = orca.yaml setup이 요구하는 Node · Python 3.11~3.14
FROM node:22-bookworm

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      openssh-server sudo curl ca-certificates git python3 python3-venv python3-pip gh \
 && rm -rf /var/lib/apt/lists/* \
 && mkdir -p /run/sshd \
 && rm -f /etc/ssh/ssh_host_* \
 && printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\nPermitRootLogin no\n' > /etc/ssh/sshd_config.d/orca.conf \
 && echo 'node ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/node

# codex는 npm 전역(/usr/local/bin), 나머지는 공식 설치 스크립트가 node 홈에 둔다
RUN npm install -g @openai/codex
USER node
RUN curl -fsSL https://claude.ai/install.sh | bash \
 && curl -fsSL https://opencode.ai/install | bash \
 && curl -fsSL https://antigravity.google/cli/install.sh | bash
USER root
# SSH 비대화형 명령은 셸 프로필을 읽지 않으므로 PATH에 있는 /usr/local/bin에 링크한다
RUN ln -s /home/node/.local/bin/claude /usr/local/bin/claude \
 && ln -s /home/node/.local/bin/agy /usr/local/bin/agy \
 && ln -s /home/node/.opencode/bin/opencode /usr/local/bin/opencode \
 && claude --version && codex --version && opencode --version && agy --version

COPY entrypoint.sh /usr/local/bin/orca-docker-ssh-entrypoint
EXPOSE 22
ENTRYPOINT ["/usr/local/bin/orca-docker-ssh-entrypoint"]
