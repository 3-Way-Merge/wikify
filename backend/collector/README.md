# `collector/` 인계 노트 (소유: 최수빈, MVP 1 추가 구현: 홍석진)

12/14 MVP 1 시연 일정을 맞추려고 홍석진이 아래 읽기 API와 Google 로그인을 더했습니다(AGENTS.md §2.4). 수집(Notion·URL·PDF·텍스트)과 원문 저장은 최수빈의 기존 구현 그대로입니다.

## 1. 이번에 더한 것

| 엔드포인트 | 위치 | 비고 |
| --- | --- | --- |
| `GET /api/sources/` | `views.SourceListView` | 등록순(`collected_at`, `id`), `latest_version_no`는 annotation(쿼리 수 일정) |
| `GET /api/chunks/{chunk_id}/` | `views.ChunkDetailView` | `version_collected_at` = 그 청크가 속한 `source_version.created_at` |
| `GET/POST /api/topics/`, `DELETE /api/topics/{topic_id}/` | `views.TopicListView`·`TopicDetailView`, `services.create_topic` | 같은 `(keyword, channel)`은 `409 DUPLICATE_TOPIC`(DB 제약으로 판정) |
| `POST /api/auth/google/` | `auth/views.py`, `auth/google.py` | 코드 교환 → id_token 클레임 확인 → 허용 이메일 확인 → 서명 토큰 발급 |
| Bearer 인증 클래스 | `auth/authentication.py` | `config/settings.py`의 `DEFAULT_AUTHENTICATION_CLASSES`에 `DevBypassAuthentication` 다음으로 연결 |

## 2. Google 로그인

- 흐름: 프론트엔드가 Google 인가 화면(`response_type=code`, `scope=openid email profile`)으로 보내고, `/auth/google/callback`에서 받은 `code`와 `redirect_uri`를 이 API로 넘깁니다. 백엔드는 `https://oauth2.googleapis.com/token`에서 코드를 바꾸고, 받은 id_token의 `iss`·`aud`·`exp`·`email_verified`를 확인합니다. 토큰 엔드포인트에서 TLS로 직접 받은 id_token이라 서명 검증은 하지 않습니다(OIDC Core 3.1.3.7).
- 허용 이메일: `AUTH_ALLOWED_EMAILS`(쉼표 구분). 비어 있으면 아무도 로그인하지 못합니다. 목록 밖 계정은 `403 FORBIDDEN`이고, 요청마다 다시 확인하므로 목록에서 빼면 기존 토큰도 바로 막힙니다.
- 토큰: `django.core.signing`으로 서명한 `{"uid": ...}`, 12시간(`ACCESS_TOKEN_TTL_SECONDS`). 새 의존성은 없습니다.
- 설정: `.env`에 `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `AUTH_ALLOWED_EMAILS`, `VITE_GOOGLE_OAUTH_CLIENT_ID`(앞 ID와 같은 값)를 적습니다. Google Cloud 콘솔 절차는 `.env.example`의 주석에 있습니다. 실제 Google로 끝까지 로그인해 본 적은 아직 없습니다(테스트는 Google 응답을 가짜로 바꿔 확인).
- `DEV_BYPASS_AUTH=true`면 지금처럼 `demo@local`로 통과합니다. `DJANGO_DEBUG=false`인데 켜져 있으면 서버가 기동하지 않습니다(`config/settings.py`). 그래서 운영 서버에서는 "데모 모드로 들어가기"를 쓸 수 없고 Google 로그인만 됩니다.

## 3. 남은 일 (최수빈)

1. T22: `POST /api/internal/topics/collect/`와 토픽 자동 수집(arXiv·RSS). `backend/dags/topic_collect_dag.py`가 이 경로를 부르지만 아직 없어서 404입니다. 토픽 등록·목록 화면(S08)은 동작합니다.
2. T19: Notion 증분 수집(`last_edited`)·이미지 재조회
3. T20: 운영 compose(backend·airflow·nginx HTTPS, Nori ES 이미지). 운영 도메인을 Google 콘솔의 승인된 원본·리디렉션 URI에 추가합니다.
4. `news` 채널: 모델 선택지에는 있지만 쓸 수 있는 소스가 정해지지 않았습니다(DR19). 팀이 빼기로 하면 모델 선택지·serializer·화면 select를 함께 바꿉니다.

## 4. 테스트

```bash
cd backend && pytest collector    # 읽기 API 16개, Google 로그인 16개 포함
```
