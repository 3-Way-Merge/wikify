# 로컬 인프라 운영 가이드 (`infra/`)

로컬 단독 실행 기준입니다. **PostgreSQL 16**(단일 진실 공급원)과 **Elasticsearch 8.15.3 + analysis-nori**(파생 검색 색인) 두 컨테이너만 Docker로 띄우고, Django 백엔드와 Vue 프론트엔드는 호스트(`localhost`)에서 직접 실행합니다.

## 1. 실행 및 초기화

```bash
# 1) 환경변수 준비 (최초 1회)
cp .env.example .env

# 2) PostgreSQL + Elasticsearch(Nori) 기동
docker compose -f infra/docker-compose.yml up -d --build

# 3) DB 마이그레이션 및 데모 데이터·ES 색인 적재
cd backend
POSTGRES_HOST=localhost .venv/bin/python manage.py migrate
POSTGRES_HOST=localhost .venv/bin/python manage.py loaddata demo
POSTGRES_HOST=localhost .venv/bin/python manage.py reindex_wiki
```

- 빈 위키에서 처음부터 컴파일을 시연하려면 `loaddata demo` 대신 `loaddata demo_sources`를 씁니다(프리셋 스키마 3종 + 초기 원문 2건).
- Nori 플러그인 확인: `curl -fsS http://localhost:9200/_cat/plugins` (`analysis-nori 8.15.3` 출력)
- 데이터 유지 종료: `docker compose -f infra/docker-compose.yml down`
- 볼륨 포함 완전 초기화: `docker compose -f infra/docker-compose.yml down -v`

## 2. 로컬 폴더 수집 (선택)

호스트 폴더의 `.md` 파일을 수집하려면 `.env`에 절대 경로를 설정합니다.

```dotenv
LOCAL_SOURCE_ROOTS=inbox=/abs/path/to/wikify/inbox
```
