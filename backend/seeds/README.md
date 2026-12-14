# 시드 데이터 (`backend/seeds/`)

로컬 시연과 단위 테스트용 고정 데이터입니다.

- **가상 원문 시드 5건 + 가상 위키 5건**: 초기 2 · 보강 1 · 충돌 1 · 노이즈 1 구성 (`sources/`, `wiki/`)
- **프리셋 `WikiSchema` 3종 (`schemas.json`)**: `개념 위키`, `논문 리서치`, `이슈 브리핑`

## 가상 원문 5건 (`sources/`)

| 파일 | 역할 | 제목 |
| --- | --- | --- |
| `01-initial-rag-notes.md` | 초기 | RAG 스터디 노트 |
| `02-initial-search-notes.md` | 초기 | 검색 기법 정리: BM25와 벡터 검색 |
| `03-reinforce-hybrid-rrf.md` | 보강 | 하이브리드 검색에서 RRF를 쓰는 이유 |
| `04-conflict-chunk-size.md` | 충돌 | 청크 크기 권장값을 다시 본다 |
| `05-noise-cafe-review.md` | 노이즈 | 성수동 카페 방문 후기 |

## DB 적재 및 시연 리셋

```bash
cd backend
POSTGRES_HOST=localhost .venv/bin/python manage.py flush --no-input
POSTGRES_HOST=localhost .venv/bin/python manage.py loaddata demo
POSTGRES_HOST=localhost .venv/bin/python manage.py reindex_wiki
```

1. 빈 위키에서 컴파일부터 시연하려면 `loaddata demo` 대신 `loaddata demo_sources`를 실행합니다.
2. Dreaming 시연용 추가 원문 3건은 수집 화면에서 직접 등록하거나 `manage.py loaddata dreaming`으로 넣습니다.
3. 위키 화면 우측 상단 **"Dreaming 실행"** 버튼(또는 `POST /api/wiki/dreaming/run/`)으로 Dreaming을 실행하고, 결과는 브리핑 카드와 **제안 검수(`/proposals`)**에서 확인합니다.

## Fixture 재생성

원문(`sources/`), 위키(`wiki/`), `manifest.json`을 고친 뒤 `backend/`에서 재생성합니다.

```bash
.venv/bin/python seeds/build_fixture.py
```
