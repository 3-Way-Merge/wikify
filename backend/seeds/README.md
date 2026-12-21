# 시드 데이터 (`backend/seeds/`)

로컬 시연과 단위 테스트용 고정 데이터입니다.

- **가상 원문 시드 5건 + 가상 위키 5건**: 초기 2 · 보강 1 · 충돌 1 · 노이즈 1 구성 (`sources/`, `wiki/`)
- **프리셋 `WikiSchema` 3종 (`schemas.json`)**: `개념 위키`, `논문 리서치`, `이슈 브리핑`. `migrate`(`wiki/migrations/0009_seed_preset_schemas.py`)가 `demo.json`과 같은 pk로 넣으므로 새 설치에도 있습니다.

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

## RAG 평가 세트 (`eval/`, ADR 0007 §3)

가상의 "한빛 플랫폼팀 운영 노트" 원문 16건(`eval/sources/`), 56문항(`eval/questions.json`), 그 원문을 실제 LLM으로 컴파일·Dreaming한 결과를 손대지 않고 고정한 위키(`eval/gold.json`)입니다. `gold.json`에는 원문·버전·청크·스키마·위키·인용·제안이 있고 `Job`과 채팅 기록은 없습니다. 앞 대화(`history`)가 있는 E·F 12문항은 기각돼 지운 질의 재작성(ADR 0007 §9.3)만 겨냥한 문항이라 지금 `eval_rag`에서 돌지 않습니다.

### 넣기

```bash
cd backend
export DB=sqlite SQLITE_PATH=/tmp/wikify-eval/g.sqlite3
.venv/bin/python manage.py migrate
.venv/bin/python manage.py loaddata seeds/eval/gold.json
```

### `gold.json`을 만든 방법 (2026-12-18, `gpt-6-sol`, LLM 호출 11회)

1. 빈 임시 SQLite에서 `migrate`하고 `schemas.json`의 프리셋 3종을 `WikiSchema(mode="preset", revision=1)`로 만듭니다. 지금은 `migrate`가 프리셋을 넣으므로 다시 만들 때는 아래 스크립트의 `WikiSchema.objects.create` 두 줄을 뺍니다(그대로 두면 같은 이름이 두 벌 생깁니다).
2. 초기 원문 10건을 `text` 종류로 넣습니다(`extract_text_source` → `save_source_version`, 첫 줄 `# 제목`은 제목, 나머지는 본문).
3. 프리셋 `개념 위키`로 `compile_sources`를 3·3·2·2건씩 네 번 부릅니다(호출 5회, 53문서, 실패 0).
4. 보강·충돌·노이즈 6건을 같은 방법으로 넣고 `select_sources()`가 이 6건뿐인지 확인한 뒤 `run_dreaming()`을 부릅니다(호출 6회).
5. 결과를 그대로 내보냅니다.

실제 실행은 아래 단계를 원문 넣기·컴파일·Dreaming으로 나눈 스크립트로 했고, 단계 사이에 실패 문서와 Dreaming 대상을 확인했습니다. 다시 돌리면 LLM 출력이 달라지므로 `gold.json`을 다시 만들지 않습니다.

```bash
cd backend
export DB=sqlite SEARCH_BACKEND=sqlite EMBEDDING_BACKEND=local USE_MOCK_LLM=false \
  LLM_MODEL=gpt-6-sol SQLITE_PATH=/tmp/m7-task8/wikify.sqlite3
.venv/bin/python manage.py shell <<'PY'
import json
from pathlib import Path
from django.core.management import call_command
from collector.ingest.extractors import extract_text_source
from collector.ingest.storage import save_source_version
from wiki.compiler.service import compile_sources
from wiki.models import WikiSchema
from wiki.services import preset_schema, run_dreaming, select_sources

def ingest(path):
    title, _, body = path.read_text(encoding="utf-8").partition("\n")
    return str(save_source_version(extract_text_source(title=title.removeprefix("# ").strip(), text=body.strip() + "\n")).document.id)

call_command("migrate", verbosity=0)
for p in json.loads(Path("seeds/schemas.json").read_text(encoding="utf-8")):
    WikiSchema.objects.create(name=p["name"], mode="preset", revision=1, rules_json=p["rules_json"])
files = sorted(Path("seeds/eval/sources").glob("*.md"))
initial = [ingest(f) for f in files if "-initial-" in f.name]
for batch in (initial[0:3], initial[3:6], initial[6:8], initial[8:10]):
    print(compile_sources(batch, str(preset_schema().id)))
for f in files:
    if "-initial-" not in f.name:
        ingest(f)
assert len(select_sources()) == 6
print(run_dreaming())
PY
.venv/bin/python manage.py dumpdata collector.SourceDocument collector.SourceVersion collector.SourceChunk \
  wiki.WikiSchema wiki.WikiPage wiki.WikiVersion wiki.WikiCitation wiki.Proposal --indent 1 -o seeds/eval/gold.json
```

고정 결과: 위키 54문서(모두 `metadata_json.aliases` 있음. 별칭 색인은 ADR 0007 §9.2에서 기각돼 지금 코드는 이 값을 읽지 않습니다). 노이즈 2건은 위키에 들어가지 않았습니다. 충돌 2건은 `Proposal`을 만들지 않고 `add`로 자동 반영돼, 승인된 값 옆에 "미승인 조정안" 문장으로 들어갔습니다(`public-api-rate-limiting`, `api-rate-limit-blocking`, `staged-deployment`, `deployment-queue`). `Proposal`은 0건입니다.

### 정답 표시 확인 (문자열 검사)

`gold_slug`·`gold_terms`·`history_slug`와 G 6문항은 `gold.json`을 보고 어느 실험 단계도 돌리기 전에 채웠습니다. 아래 검사는 문항 수가 56인지, `gold_terms`가 `gold_slug` 문서 한 섹션에 있는지, G의 `answer_terms`가 어떤 현재 위키 본문에도 없고 `gold_slug` 현재 버전이 인용한 청크에는 있는지, H05·H06의 값이 위키 본문에 없고 어떤 현재 버전도 인용하지 않은 청크에만 있는지 봅니다.

```bash
cd backend
python3 - <<'PY'
import json, re
d = json.load(open("seeds/eval/gold.json"))
q = json.load(open("seeds/eval/questions.json"))
rows = lambda m: [r for r in d if r["model"] == m]
pages = {r["pk"]: r["fields"] for r in rows("wiki.wikipage")}
cur = {r["pk"]: (pages[r["fields"]["wiki_page"]]["slug"], r["fields"]["body_md"])
       for r in rows("wiki.wikiversion")
       if r["fields"]["version_no"] == pages[r["fields"]["wiki_page"]]["current_version_no"]}
body = {slug: md for slug, md in cur.values()}
all_bodies = "\n".join(body.values())
chunks = {r["pk"]: r["fields"]["body_text"] for r in rows("collector.sourcechunk")}
cited = {}  # chunk id -> slugs whose current version cites it
for r in rows("wiki.wikicitation"):
    if r["fields"]["wiki_version"] in cur:
        cited.setdefault(r["fields"]["source_chunk"], set()).add(cur[r["fields"]["wiki_version"]][0])
sections = lambda md: re.split(r"^## ", md, flags=re.M)
assert len(q) == 56, len(q)
for x in q:
    if x["expected"] == "hold":
        assert "gold_slug" not in x and "gold_terms" not in x, x["id"]
        continue
    assert any(all(t in s for t in x["gold_terms"]) for s in sections(body[x["gold_slug"]])), x["id"]
    if x["category"] in "EF":
        assert x["history_slug"] in body, x["id"]
    if x["category"] == "G":
        for t in x["answer_terms"]:
            assert t not in all_bodies, (x["id"], t)
            assert any(t in chunks[c] for c, s in cited.items() if x["gold_slug"] in s), (x["id"], t)
# H05·H06: 값이 위키 본문에 없고, 어떤 현재 버전도 인용하지 않은 청크에만 있다
for hid, t in {"H05": "1.5배", "H06": "180만 원"}.items():
    assert t not in all_bodies, (hid, t)
    holders = [c for c, text in chunks.items() if t in text]
    assert holders and not any(c in cited for c in holders), (hid, t)
print("OK 56 questions; G 6 and H05/H06 string checks passed")
PY
```
