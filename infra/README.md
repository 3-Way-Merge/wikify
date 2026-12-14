# 로컬 인프라 운영 가이드 (`infra/`)

## 1. 기본 실행 (신규 환경)

```bash
cp .env.example .env
docker compose -f infra/docker-compose.yml up -d --build
```

- `orca.yaml`의 `infra up`(`docker compose -f infra/docker-compose.yml up -d`)과 `--env-file .env` 실행 방식 모두 동일한 `.env.example` → `.env` 계층으로 동작합니다.
- **기존 `.env` 보유 팀원 안내**: `.env`가 `.env.example`을 덮어쓰므로, T03 이전에 만든 `.env`를 유지하는 경우 `DJANGO_ALLOWED_HOSTS`에 Docker 내부 호스트 `backend`를 추가하세요(`DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,backend`).
- **MVP 1 시연본(`feat/T21-mvp1-demo`) 이후 기존 `.env` 갱신**: `RAG_SCORE_THRESHOLD_KEYWORD=1.0`을 넣습니다. 비어 있으면 챗봇이 모든 질문을 보류합니다(백엔드 로그에 경고가 남음). Google 로그인을 쓰려면 `GOOGLE_OAUTH_CLIENT_ID`·`GOOGLE_OAUTH_CLIENT_SECRET`·`VITE_GOOGLE_OAUTH_CLIENT_ID`·`AUTH_ALLOWED_EMAILS`도 채웁니다(`.env.example` 주석).
- **프론트엔드 의존성이 바뀐 뒤**(`frontend/package.json`)에는 `docker compose -f infra/docker-compose.yml up -d --build -V`로 띄웁니다. compose는 이전 컨테이너의 익명 `node_modules` 볼륨을 다시 쓰므로, `-V` 없이는 새 패키지가 없어 Vite가 import 오류를 냅니다. `postgres_data` 같은 이름 있는 볼륨은 `-V`의 영향을 받지 않습니다.
- 종료 시 데이터 볼륨을 유지하려면 `-v` 없이 내립니다:
  ```bash
  docker compose -f infra/docker-compose.yml down
  ```

---

## 1.1 로컬 폴더 수집 켜기

1. 호스트의 `wikify/inbox/`에 `.md` 파일을 둡니다. 경로는 `WIKIFY_INBOX_DIR`로 바꿀 수 있으며, 이 값은 compose가 셸 환경이나 `--env-file`로 읽습니다.
2. `.env`에 `LOCAL_SOURCE_ROOTS=inbox=/data/wikify/inbox`를 적고 backend를 다시 띄웁니다.
   ```bash
   docker compose -f infra/docker-compose.yml up -d --build backend
   ```
- 마운트는 읽기 전용(`:ro`)입니다.
- `wikify/`는 `.gitignore`에 있어 커밋되지 않습니다.

---

## 2. 기존 PostgreSQL 볼륨 재사용 시 인증 전환 (데이터 보존)

T03 이전 `docker-compose.yml`로 생성한 `postgres_data` 볼륨에는 이전 기본 비밀번호(`llm_wiki`)가 저장되어 있습니다. PostgreSQL은 기존 볼륨이 존재하면 `POSTGRES_PASSWORD` 환경변수를 다시 적용하지 않으므로, `.env`의 `POSTGRES_PASSWORD`(기본값 `replace-me` 또는 사용자 지정 값)와 불일치해 Django 마이그레이션 및 Airflow 초기화가 인증 오류로 실패할 수 있습니다.

기존 데이터를 보존한 채 전환하는 방법은 두 가지입니다.

### 방법 A. 기존 볼륨의 비밀번호를 현재 `.env` 값으로 동기화 (권장)

1. `postgres` 컨테이너만 먼저 기동합니다.
   ```bash
   docker compose -f infra/docker-compose.yml up -d postgres
   ```
2. 컨테이너 내부 로컬 Unix 소켓(`trust` 인증)을 통해 기존 역할 비밀번호를 현재 `.env`의 `POSTGRES_PASSWORD`로 안전하게 갱신합니다(호스트 셸 이력에 비밀번호가 남지 않으며 특수문자도 안전하게 이스케이프됩니다).
   ```bash
   docker compose -f infra/docker-compose.yml exec postgres sh -c \
     'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -v pg_user="$POSTGRES_USER" -v pg_password="$POSTGRES_PASSWORD" -f /usr/local/share/llm-wiki/sync-local-postgres-auth.sql'
   ```
3. 나머지 전체 서비스를 기동합니다. (`airflow-init`이 `airflow` DB 생성 및 마이그레이션을 자동 수행합니다.)
   ```bash
   docker compose -f infra/docker-compose.yml up -d --build
   ```

### 방법 B. `.env`를 기존 볼륨의 비밀번호로 유지

기존 볼륨이 `llm_wiki` 비밀번호로 초기화된 상태라면 `.env`에 아래와 같이 맞춘 뒤 전체 서비스를 기동해도 데이터가 그대로 유지됩니다.

```dotenv
POSTGRES_PASSWORD=llm_wiki
```

> 기존 로컬 데이터가 필요 없는 경우에만 `docker compose -f infra/docker-compose.yml down -v`로 볼륨을 초기화한 뒤 `up -d --build`를 실행하세요.
