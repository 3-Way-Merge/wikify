# 3. 데이터 설계 (F1203)
> 서비스 기획서의 한 절이다. 전체 목차와 표기 범례는 저장소 최상위 README.md에 있다.

표기는 README 범례를 따른다.

> **기준 문서**: `docs/DB_SPEC.md`(테이블·컬럼), `docs/SPEC.md` §5·§6.2·§7·§8(외부 연동·색인·API·가공 규칙), `docs/contracts/api_examples.json`(응답 필드). 위키 쪽 코드 근거는 `main`(PR #9~#14 병합)입니다.
>
> **샘플**: 외부 소스 수치는 2026-12-10T00:22~00:25Z(UTC)에 확인했습니다. 요청은 일반 User-Agent로 호스트마다 3회 이내만 보냈고 받은 응답은 저장소에 넣지 않았습니다 [확인]. 근거의 `계산`은 확인한 수치로 계산한 값입니다.
>
> **다른 절과의 기준**: 화면 값의 출처는 → 2절(2.6), AI 호출 수와 데이터 양의 하루 추정은 → 4절(4.5), 처리·재시도 순서는 → 4절(4.4), 결정은 → 6절 DR 번호가 기준입니다. 비용 단가는 공식 가격표 확인이 필요합니다 [미확인].

## 3.1 데이터 소스 목록

| ID | 소스 | 서비스에서 맡는 역할 (`source_type`·채널) | 수집 방법 → 작업 | 판정 | 담당 |
| --- | --- | --- | --- | --- | --- |
| D1 | Notion API | 개인 필기, `notion` | `POST /api/sources/notion/`로 수집 Job(collect)을 만들고 이후 `last_edited_time` 기준으로 증분 수집(T19). 증분 수집을 부르는 DAG·엔드포인트는 아직 없음 [확인] | 조건부 가능. 실제 호출 없이 공식 문서만 확인 [확인] | 최수빈 |
| D2 | 단건 입력(URL·PDF·텍스트) | 사용자가 직접 넣는 기사·문서, `url`·`pdf`·`text` | `POST /api/sources/upload/` → 수집 Job(collect) | 사용자 입력이라 외부 샘플 확인 대상이 아님 | 최수빈 |
| D3 | arXiv API | `arxiv` 채널의 주 경로, `topic_auto` | 토픽 수집 DAG(`topic_collect`, KST 02:00, → 6절 DR18) → 토픽 Job(topic) | 가능 [확인] | 최수빈 |
| D4 | arXiv RSS (`cs.CL`) | D3 장애 때 대체하거나 `rss` 채널 시연에 쓰는 보조 경로 | D3과 같음 | 조건부 가능 [확인] | 최수빈 |
| D5 | GeekNews 피드 | `rss` 채널의 1차 후보(한국어 기술 뉴스 요약) | D3과 같음. 항목마다 topic 페이지를 1회 더 요청 | 조건부 가능 [확인] | 최수빈 |
| D6 | Google News RSS | `news` 채널 후보 | 쓰지 않음 | 불가: 피드에 이용 제한 고지가 있음 [확인] | - |
| D7 | 네이버 검색 API(뉴스) | `news` 채널 후보 | 쓰지 않음 | 불가: 약관이 AI 입력과 저장을 금지하고 신규 신청도 중단됨 [확인] | - |
| D8 | 가상 시드 (`backend/seeds/`) | 시연·테스트용 원문 5건(초기 2·보강 1·충돌 1·노이즈 1), 위키 5건, 프리셋 스키마 3종 | `loaddata demo`로 초기 원문 2건·위키 5건·프리셋 3종을 적재. 보강·충돌·노이즈 3건은 Dreaming 시연 때 텍스트(`text`)로 입력 [가정]. `backend/seeds/manifest.json`은 이 3건을 example.com 주소의 `url`로 적어 두어 URL 수집으로는 본문을 얻을 수 없음 [확인] | 가능 [확인] | 홍석진 |

- **`news` 채널**: 쓸 수 있는 소스가 없습니다(D6·D7) [확인]. FR-04를 `rss`+`arxiv`로 운영하자고 제안합니다. `docs/PLAN.md` §4 Plan B(지연 시 "뉴스 API 또는 RSS 1종")와도 다른 범위 변경이므로 팀(최수빈 주관)이 정합니다(→ 6절 DR19) [미확인: 팀 결정].
  - 정하기 전까지 S08은 RSS·arXiv만 받고 `news`는 "미지원"으로 표시합니다 [가정] (→ 2절(2.7)). DB 계약 `topic.channel`과 `api_examples.json`의 `GET /api/topics/` 예시에는 `news`가 그대로 있습니다 [확인].
  - 기사 한 건이 꼭 필요하면 D2(`source_type=url`)로 직접 넣을 수 있습니다 [확인].

## 3.2 샘플 확인 결과 (확인 항목별)

**주 소스**

| 확인 항목 | D1 Notion API | D3 arXiv API | D5 GeekNews 피드 | D8 가상 시드 |
| --- | --- | --- | --- | --- |
| 접근 방법·호출 제한 | Internal Integration 토큰을 씀 [확인: `docs/SPEC.md` §5]. 페이지를 연결에 공유해야 하는지는 [미확인]. 연결마다 분당 180회(Business 이상은 600회)이고, 넘으면 `429`와 `Retry-After`가 옴. `529`도 같은 방식으로 재시도 [확인]. 실제 워크스페이스 접근·플랜은 [미확인](T04) | 키 없이 `https://export.arxiv.org/api/query` 호출(http는 https로 리다이렉트됨). API·RSS를 합쳐 3초에 1회, 동시 연결 1개. 요청당 최대 2,000건, 합계 30,000건 [확인] | `news.hada.io/rss/news`가 `302`로 FeedBurner Atom을 줌. 키 없음. 약관 제10조가 "과도한 자동화 요청"을 금지 [확인]. 수치 한도는 [미확인] | 저장소 파일 `backend/seeds/sources/*.md`와 `backend/seeds/demo.json` [확인]. 호출 제한 없음 |
| 갱신 주기 | 사용자가 편집할 때마다 바뀜. 증분 판정 필드는 `last_edited_time` [확인]. 정밀도가 분 단위인지는 [미확인] | 발표는 일~목 20:00(미 동부)이고 금·토는 없음 [확인]. KST로는 월~금 10:00 [확인: 계산]. 같은 질의는 하루 1회면 충분 [확인: 매뉴얼] | 표본 20건이 KST 01:35~08:32(6.9시간)에 걸침 [확인]. 피드 한 번에 약 7.9시간분 [가정: 계산] | 갱신 없음. 고치면 `backend/seeds/build_fixture.py`로 다시 만듦 [확인] |
| 데이터 양 | 시연 5페이지에 호출 약 35회(블록 50개·중첩 5개로 가정) [가정: 계산]. 하루 변경 0~5페이지 [가정] | 구절 "retrieval augmented generation"의 전체 일치 6,305건, 최근 7일 33건(4.7건/일), 그 전 7일 46건(6.6건/일) [확인: 계산]. 발표 1회당 약 6.6건 [확인: 계산]. 초록 평균 1,502자(약 375토큰 [가정]). 필터 호출·토큰 추정 → 4절(4.5) | 하루 46~61건 [가정: topic id 증가로 계산]. 피드 1회에 20건 [확인]. 제목에 RAG·검색·임베딩·벡터가 든 글 0/20 [확인] | 원문 5건(7,052 bytes, 문단 32개), 위키 5건(H2/H3 섹션 14개) [확인] |
| 항목과 결측 | 블록 `type` 34종. API가 지원하지 않는 블록은 `unsupported`로 옴 [확인]. `heading_4`는 `docs/SPEC.md` §5 변환 범위에 없음 [확인] | entry `id`·`title`·`summary`·`published`·`updated`·`author`·`link`·`category`는 100/100. `comment` 63, `journal_ref` 4, `doi` 5이고 라이선스 필드는 없음 [확인]. 초록에 줄바꿈이 있는 건 9, LaTeX `$`가 있는 건 10 [확인] | entry 필드 7개가 20/20에 모두 있음. 원문 기사 URL·태그 필드는 없음 [확인]. `content`는 18/20이 `…`로 잘려 topic 페이지 요약(3,246자)을 따로 받아야 함 [확인] | 역할별 5건, 결측 없음 [확인] |
| 식별자 | 페이지·블록 `id`는 하이픈이 있는 UUID [확인]. URL의 32자리 표기는 [미확인]. 시드는 하이픈 없는 32자리 hex를 씀 [확인: `backend/seeds/demo.json`] | `http://arxiv.org/abs/2612.13150v1` 형식(v1 91건, v2 9건) [확인]. `external_id`는 `vN`을 뗀 `https://arxiv.org/abs/…` [가정] | entry `id` = `https://news.hada.io/topic?id=N`(약 37자, utm 없음) [확인]. 이것을 `external_id`로 씀 [가정] | `{테이블번호:08d}-0000-4000-8000-{순번:012d}`. 청크는 끝 12자리가 원문 번호 6자리 + 문단 번호 6자리 [확인: `backend/seeds/build_fixture.py`] |
| 시각과 시간대 | `last_edited_time`·`created_time`은 ISO 8601 UTC [확인]. 저장할 컬럼이 없음 [확인: `docs/DB_SPEC.md`] | `published`(v1 제출)·`updated`(받은 버전)는 `Z`(UTC). `submittedDate` 필터는 GMT [확인] | `published`·`updated`는 `+09:00` [확인]. 저장 전에 UTC로 바꿈 [가정] | `collected_at`·`created_at`이 2026-12-07T09:00:00Z로 고정 [확인] |
| 이용 조건 | 근거는 공식 문서 3건(request-limits, block, file-object) [확인]. 개인 Notion 원문과 토큰은 Git에 커밋하지 않음 [확인: `AGENTS.md` §5] | 메타데이터는 CC0. PDF·소스는 허락 없이 저장·제공할 수 없고 abs 페이지로 안내하라고 권함. arXiv가 보증한다는 표시는 금지 [확인] | robots.txt가 `ai-input=yes`·`ai-train=no`이고 `/topic`을 허용 [확인]. 저작권은 게시자에게 있고 출처·원문 URL 표기가 원칙 [확인]. 제3자의 저장·재사용 허락은 [미확인] | 팀이 만든 가상 데이터 [확인] |
| 지난 데이터 처리 | 처음에 전체를 한 번 받고, 이후에는 `last_edited_time`이 바뀐 페이지만 받음 [가정]. 휴지통 판정은 `in_trash` [확인]. 지운 페이지의 기존 버전은 보존 [가정] | `submittedDate` 최근 7일 창을 매일 밀어 가며 조회해 며칠 빠져도 메움 [가정]. 개정판(v2)은 본문이 바뀐 경우만 새 버전 [가정] | 피드가 약 8시간분만 담아 지난 글을 소급할 수 없음 [가정] | 초기 2건은 fixture로, 3건은 시연 때 입력 [확인: 역할 구성] |

**보조·제외 후보**

| 확인 항목 | D4 arXiv RSS `cs.CL` | D6 Google News RSS | D7 네이버 검색 API(뉴스) |
| --- | --- | --- | --- |
| 접근·제한 | 키 없음. HTTP 200, 402,671 bytes. 제한은 D3과 같은 3초에 1회 [확인] | 키 없음. 한 번에 100건까지 관찰했으나 상한 문서는 [미확인] | 키 헤더 2개 필요, 하루 25,000회 [확인: 문서]. 실제 호출은 하지 않음 [미확인] |
| 갱신 주기 | 하루 1회, `Cache-Control` 약 23.6시간, `skipDays`는 토·일 [확인] | 결과가 날짜순이 아니고 `ttl`도 없음 [확인]. 공식 주기는 [미확인] | `sort=date` 지원 [확인: 문서] |
| 데이터 양 | 1회 188건(new 80·cross 53·replace 33·replace-cross 22) [확인]. 키워드 API의 약 28배 [확인: 계산] | 최근 7일 25건(3.6건/일) [확인: 계산], 사건으로 묶으면 약 1.7건/일 [가정: 손으로 묶음] | [미확인] |
| 항목·결측 | `description`에서 `Abstract:` 뒤를 잘라 내야 함. DOI는 2/188 [확인] | `description`에 요약이 없고 제목·매체명뿐이라 인용 근거가 될 수 없음 [확인] | 요약 패시지와 `<b>` 태그만 있음 [확인: 문서] |
| 식별자 | `link`가 버전 없는 abs URL이라 D3과 같은 `external_id`가 됨 [가정] | `guid`가 최대 447자. 100건 중 18~21건이 `VARCHAR(255)`를 넘음. 링크가 원문 기사로 가지 않음 [확인] | 정규화한 `originallink` [가정] |
| 시각 | `pubDate`(RFC 822, `-0500`) [확인] | `pubDate`(GMT)에 `07:00:00` 고정값이 많음 [확인] | `pubDate`(`+0900`) [확인: 문서 예시] |
| 이용 조건 | 항목마다 `dc:rights` 라이선스가 있음(예: CC BY 4.0) [확인] | 피드 고지: 개인 피드 리더의 비상업 표시 용도만 허용 [확인] | 특약 2.3이 저장·캐싱과 AI 입력을 금지하고, 2.4가 보관을 21일로 제한. 2026-07-30부터 신규 신청을 받지 않음 [확인] |
| 지난 데이터 | 1회 발표분만 있어 소급할 수 없음 [가정] | `when:7d` 연산자가 동작했으나 공식 문서는 [미확인] | `start` 최대 1,000 [확인: 문서] |

**D2 단건 입력** (외부 샘플 대신 계약으로 확인)

| 확인 항목 | 결과 |
| --- | --- |
| 접근 방법 | `POST /api/sources/upload/`. URL·텍스트는 JSON, PDF는 `multipart/form-data`(`source_type`, `title`, `file`) [확인: `docs/SPEC.md` §7.1] |
| 갱신 주기·데이터 양 | 사용자가 넣을 때마다. 하루 건수는 [미확인] |
| 항목과 결측 | URL 본문 추출 방식은 T05에서 정함 [미확인]. PDF 추출용 `pypdf`는 `backend/requirements.txt`에 이미 있음 [확인]. 수집 코드는 아직 없음 [확인] |
| 식별자·중복 | `url`은 정규화 URL [확인: `docs/DB_SPEC.md` §2]. `pdf`·`text`는 `external_id` 규칙이 없음 [미확인]. 같은 본문 재입력은 `content_hash`로 `409 DUPLICATE_SOURCE` [확인] |
| 시각 | 원천 시각이 없어 수집 시각(`collected_at`, `source_version.created_at`)만 남음 [확인] |
| 이용 조건 | 사용자가 넣는 기사·PDF의 저작권 확인은 사용자 몫으로 둠 [가정] |

## 3.3 샘플 결과가 바꾸는 기획

| 기획 항목 | 결정·영향 |
| --- | --- |
| 준비 일정 | 12/11 통합 전에 남은 외부 조건은 Notion 토큰과 페이지 접근 확인(T04)입니다. 수집(T04~T07)과 `search_rag` DB Mock은 아직 병합 전입니다 [확인]. 확인이 늦으면 시드로 통합을 리허설합니다(→ 6절(6.3)). arXiv와 GeekNews는 키가 필요 없어 T22(12/16~17)에서 바로 구현할 수 있습니다 [확인]. 피드는 표준 `xml.etree`로 RSS와 Atom을 모두 읽을 수 있습니다(`feedparser`는 `backend/requirements.txt`에 없음) [확인: 샘플 분석]. 실제 LLM은 녹화용으로 4회만 불러(PR #23) 토픽 필터 품질은 [미확인]입니다 |
| 수집 주기 | `topic_collect`는 UTC 17:00(KST 02:00), `wiki_dreaming`은 UTC 18:00(KST 03:00)에 하루 1회 돕니다(→ 6절 DR18) [확인: `backend/dags/`]. arXiv는 하루 1회면 충분합니다 [확인]. GeekNews는 하루 1회면 하루 글의 약 1/3만 봅니다 [가정: 계산]. 6시간 간격으로 돌릴지는 팀이 정합니다 [미확인] |
| 최신성 | arXiv 논문은 제출 후 공개까지 1~4일이 걸릴 수 있습니다 [확인]. 공개(KST 10:00)부터 수집(다음 날 02:00)까지 16시간이고 [확인: 계산], 03:00 Dreaming을 거쳐 아침 브리핑(S04)에 나옵니다. KST 일·월 02:00 실행에서 새 건이 0건인 것은 정상입니다 [확인: 계산]. GeekNews는 수집 직전 약 8시간분만 들어옵니다 [가정]. Notion 증분 수집을 누가 언제 부를지는 [미확인]입니다(→ 3.1 D1) |
| 발표 시점 데이터 양 | 시드는 원문 5건(fixture 2건 + 시연 입력 3건), 위키 5건, ES 섹션 14건입니다 [확인]. Notion 시연 5페이지 수집은 API 호출 약 35회입니다 [가정: 계산]. arXiv 토픽 1개는 첫 실행(최근 7일 창)에 후보 약 33건, 이후 발표일마다 약 6.6건이 필터에 들어갑니다 [확인: 계산]. 필터 통과 수는 [미확인]이고, 하루 증가량·12/17~12/20 합계·전체 크기는 → 4절(4.5)이 기준입니다. 시연하는 밤에 RAG 관련 새 글이 0건일 수 있으므로 Dreaming 시연은 시드 3건으로 준비합니다 [가정] |
| 화면 항목 | S08 채널 선택지는 RSS·arXiv만 두고 `news`는 팀 결정(→ 6절 DR19) 전까지 "미지원"으로 표시합니다 [가정]. S09의 날짜는 "수집일"로 이름 붙입니다(논문 제출일이 아님). S03 출처 팝오버에서는 GeekNews 근거가 원문 기사가 아니라 요약이라는 점을 표시합니다 [가정]. S04는 새 원문이 없던 밤에도 0건으로 표시합니다 [확인: `backend/wiki/services.py`, `backend/wiki/review/services.py`, PR #12·#13] |
| 중복 기준 | arXiv `external_id`에서 `vN`을 떼므로 API로 받은 것과 RSS로 받은 것이 같은 문서가 됩니다 [가정]. 여러 매체가 같은 사건을 다룬 기사는 키 제약으로 막을 수 없어 LLM 신규성 필터(FR-04)가 걸러야 합니다 [확인]. Notion 이미지의 서명 URL은 로컬 경로로 바꾼 뒤 `content_hash`를 계산합니다(→ 3.4) [가정] |
| 날짜 기준 | 원천마다 시간대가 다릅니다(arXiv `Z`, arXiv RSS `-0500`, GeekNews `+09:00`) [확인]. 저장하기 전에 모두 UTC로 바꾸고 화면에서만 KST로 표시합니다 [확인: `AGENTS.md` §5]. 원천 시각(제출·게시·편집)은 `source_version.metadata_json`에 둡니다 [가정]. 화면의 "수집일"은 인용한 원문 **버전**의 수집 시각(`source_version.created_at`)으로 통일합니다. S03 팝오버·S05 근거는 `GET /api/chunks/{chunk_id}/`의 `version_collected_at`(PR #15에서 계약 예시에 추가 제안), S09 타임라인은 `…/versions/`의 `sources[].collected_at`을 씁니다(→ 6절 DR16). 문서 최초 수집 시각(`document.collected_at`)은 원문을 다시 수집한 경우에만 함께 보입니다 [가정: T07 구현, 최수빈·김혜현 검토]. 월요일에 처음 수집한 문서를 수요일에 다시 수집해 v2를 인용했다면 수집일은 수요일입니다. ES `citations.collected_at`도 버전 시각을 쓰는 것이 맞습니다 [가정: 김혜현] |
| 표시 범위 | arXiv는 제목·저자·초록까지만 쓰고 PDF는 저장하지 않습니다. 원본 링크는 abs 페이지입니다 [가정: 확인한 이용 조건에 따른 설계]. GeekNews는 요약까지만 쓰고 원문 기사는 크롤링하지 않으며 학습에도 쓰지 않습니다 [가정]. 위키를 한국어로 써도 `quote_text`는 영어 원문에서 잘라 낸 구간 그대로 저장됩니다. 그래야 인용 일치 검증(정규화 후 부분 문자열)을 통과합니다 [확인: `docs/SPEC.md` §8.1] |
| 초기 적재 | `loaddata demo`로 시드 사용자 1명, 프리셋 스키마 3종(`개념 위키`·`논문 리서치`·`이슈 브리핑`, 모두 revision 1), 원문 2건(버전 2건·청크 14개), 위키 5건(버전 5건·인용 33건)을 넣습니다 [확인: `backend/seeds/demo.json`]. 프리셋은 데이터 마이그레이션 없이 이 fixture로만 들어갑니다 [확인: `backend/*/migrations/`]. 그래서 fixture 없이 시작하면 S02에 고를 스키마가 없고, 컴파일 이력도 없으면 Dreaming은 새 문서 스키마(→ 6절 DR13. 같은 이름의 개정판이 생겨도 가장 낮은 revision을 씀)를 정하지 못해 Job이 실패합니다 [확인: `backend/wiki/services.py` `new_page_schema`]. fixture 적재는 재색인을 부르지 않으므로 ES 구현(T16) 뒤에는 위키 5건을 따로 재색인해야 합니다(→ 3.8) [확인]. 토픽 첫 실행은 arXiv 최근 7일 창을 받습니다 [가정] |

## 3.4 원본 데이터: 저장 항목·식별자·시각·중복 기준

- **저장 단위** [확인: `docs/DB_SPEC.md` §2~§4]: 문서는 `source_document`, 본문 스냅샷은 `source_version`, 인용할 수 있는 구간은 `source_chunk`에 둡니다. `source_version`은 UPDATE하지 않습니다.
- **중복 판단** [확인]: 같은 `(source_type, external_id)`면 같은 문서입니다. 같은 `(document_id, content_hash)`면 새 버전을 만들지 않습니다. 업로드가 중복되면 `409 DUPLICATE_SOURCE`를 돌려줍니다. 같은 URL이라도 `source_type`이 다르면(`url`과 `topic_auto`) 다른 문서가 됩니다.
- **`content_hash`**: 정규화한 본문의 SHA-256입니다 [확인]. 정규화 규칙은 T06에서 정합니다 [미확인]. 시드의 해시는 파일 바이트로 계산한 값이라 나중에 수집기가 계산한 값과 다를 수 있습니다 [확인: `backend/seeds/README.md`]. 공백을 정규화하고 이미지 URL을 로컬 경로로 바꾼 뒤 계산하자고 제안합니다 [가정].
- **시각**: `source_document.collected_at`은 최초 수집 시각, `source_version.created_at`은 그 버전을 수집한 시각입니다 [확인]. 화면마다 어느 쪽을 쓰는지는 → 3.3 날짜 기준.

| `source_type` | 원천 | `external_id` | `original_url` | `body_md` | `source_chunk.locator` | `source_version.metadata_json` |
| --- | --- | --- | --- | --- | --- | --- |
| `notion` | D1 | 정규화한 페이지 ID [확인]. 하이픈을 넣을지는 [미확인] | Notion 페이지 URL | `docs/SPEC.md` §5 범위의 Markdown이며 이미지는 로컬 경로로 바꿈 [확인] | 블록 ID [확인] | `last_edited_time`과 로컬 이미지 경로 [가정]. 명세에 이 키가 없어 `docs/DB_SPEC.md`에 먼저 정해야 함 [미확인] |
| `url` | D2 | 정규화 URL [확인] | 입력 URL | 추출한 본문 [미확인: T05] | 문단 위치 [확인] | - |
| `pdf` | D2 | 규칙 없음 [미확인] | NULL [가정] | 추출한 텍스트 | 페이지·문단 위치 [확인] | - |
| `text` | D2 | 규칙 없음 [미확인] | NULL [가정] | 입력 텍스트 | 문단 위치 [확인] | - |
| `topic_auto`(arxiv) | D3·D4 | `https://arxiv.org/abs/{ID}`(`vN` 제거) [가정] | abs 페이지 | 제목·저자·초록 [가정] | 초록 문단 [가정] | `published`, `updated`, 버전, 분류, DOI [가정] |
| `topic_auto`(rss) | D5 | entry `id`(topic URL) [가정] | GeekNews topic URL [가정] | topic 페이지의 요약 전문 [가정] | 문단 위치 | 원문 기사 URL, UTC로 바꾼 게시 시각 [가정] |
| 시드 | D8 | `notion` 2건은 32자리 hex, 나머지 3건은 example.com URL [확인: `backend/seeds/manifest.json`]. 시연에서 텍스트로 넣으면 `text` 규칙을 따름(규칙 없음) [미확인] | `https://example.com/...` | 파일 원문 | `p{n}`(문단 순번) [확인] | NULL [확인] |

- `topic_id`는 `topic_auto`면 해당 토픽이고, 사용자가 직접 넣은 원문이면 NULL입니다 [확인].
- `topic`은 사용자가 입력한 설정 원본입니다. 컬럼은 `keyword`, `channel`, `exclude_rules`, `is_active`이고 `UNIQUE(keyword, channel)`입니다 [확인]. 이 테이블에는 RSS 피드 URL을 둘 컬럼이 없습니다 [확인]. 코드 상수·환경변수·컬럼 추가 중 무엇으로 할지 명세에 먼저 정해야 합니다 [미확인].

## 3.5 저장 구조: ERD (PostgreSQL 12 테이블)

```mermaid
erDiagram
    topic |o--o{ source_document : "topic_id (수동 입력은 NULL)"
    source_document ||--|{ source_version : "document_id"
    source_version ||--o{ source_chunk : "source_version_id"
    source_chunk ||--o{ wiki_citation : "source_chunk_id"
    wiki_schema ||--o{ wiki_version : "schema_id"
    wiki_page ||--|{ wiki_version : "wiki_page_id"
    wiki_version ||--o{ wiki_citation : "wiki_version_id"
    wiki_version ||--o{ wiki_relation : "wiki_version_id"
    wiki_page ||--o{ wiki_relation : "target_page_id"
    wiki_page ||--o{ proposal : "wiki_page_id"
    wiki_version ||--o{ proposal : "base_version_id"

    topic {
        UUID id PK
        VARCHAR(120) keyword UK "UNIQUE(keyword, channel)"
        VARCHAR(24) channel UK "news, rss, arxiv"
        TEXT exclude_rules "NULL"
        BOOLEAN is_active "기본 true"
        TIMESTAMPTZ created_at
    }
    source_document {
        UUID id PK
        UUID topic_id FK "NULL"
        VARCHAR(24) source_type UK "notion, url, pdf, text, topic_auto"
        VARCHAR(255) external_id UK "UNIQUE(source_type, external_id)"
        TEXT title
        TEXT original_url "NULL"
        TIMESTAMPTZ collected_at "최초 수집"
    }
    source_version {
        UUID id PK
        UUID document_id FK, UK
        INTEGER version_no UK "UNIQUE(document_id, version_no)"
        VARCHAR(64) content_hash UK "UNIQUE(document_id, content_hash)"
        TEXT body_md "불변 스냅샷"
        JSONB metadata_json "NULL, 자격정보 금지"
        TIMESTAMPTZ created_at "버전 수집 시각"
    }
    source_chunk {
        UUID id PK
        UUID source_version_id FK, UK
        VARCHAR(255) locator UK "UNIQUE(source_version_id, locator)"
        TEXT body_text
        INTEGER ordinal
    }
    wiki_schema {
        UUID id PK
        VARCHAR(100) name
        VARCHAR(16) mode "preset, chat"
        INTEGER revision "같은 name 최대+1, DB UNIQUE 없음"
        JSONB rules_json
        TIMESTAMPTZ created_at
    }
    wiki_page {
        UUID id PK
        VARCHAR(255) slug UK "생성 후 불변"
        TEXT title
        INTEGER current_version_no "wiki_version.version_no 논리 참조"
        BOOLEAN user_edited "기본 false"
        TIMESTAMPTZ updated_at
    }
    wiki_version {
        UUID id PK
        UUID wiki_page_id FK, UK
        UUID schema_id FK
        INTEGER version_no UK "UNIQUE(wiki_page_id, version_no)"
        TEXT body_md "불변"
        JSONB sentences_json
        TEXT change_summary "NULL"
        VARCHAR(16) author_type "llm, user, proposal_accept, rollback"
        JSONB metadata_json "기본 빈 객체, category"
        TIMESTAMPTZ created_at
    }
    wiki_citation {
        UUID id PK
        UUID wiki_version_id FK
        VARCHAR(64) sentence_id "sentences_json 문장 ID"
        UUID source_chunk_id FK
        TEXT quote_text "원문에서 잘라 낸 구간"
    }
    wiki_relation {
        UUID id PK
        UUID wiki_version_id FK, UK
        UUID target_page_id FK, UK
        VARCHAR(16) relation_type UK "UNIQUE(wiki_version_id, target_page_id, relation_type)"
    }
    proposal {
        UUID id PK
        UUID wiki_page_id FK
        UUID base_version_id FK "wiki_version.id"
        VARCHAR(24) reason "conflict, delete, user_edited"
        JSONB candidate_json "op, citations, source_version_id 등"
        VARCHAR(16) status "pending, accepted, rejected"
    }
    job {
        UUID id PK
        VARCHAR(24) job_type "collect, compile, dreaming, reindex, topic"
        VARCHAR(64) input_hash
        VARCHAR(16) status "queued, running, succeeded, failed"
        JSONB result_summary "NULL"
        TEXT error_message "NULL, 자격정보 금지"
        TIMESTAMPTZ started_at "NULL"
        TIMESTAMPTZ finished_at "NULL"
        TIMESTAMPTZ created_at "대기 시작, wiki 0003"
    }
    chat_log {
        UUID id PK
        TEXT question
        TEXT answer "NULL"
        JSONB citations_json "NULL"
        VARCHAR(16) retrieval_mode "keyword, vector, hybrid"
        INTEGER latency_ms "NULL"
        TIMESTAMPTZ created_at
    }
```

**원본과 가공 구분**

| 구분 | 테이블 | 성질 |
| --- | --- | --- |
| 원본(외부·사용자 입력) | `topic`, `source_document`, `source_version`, `source_chunk` | 수집한 그대로 두며 `source_version`과 그 청크는 불변입니다 [확인] |
| 가공(LLM·코드 결과) | `wiki_schema`, `wiki_page`, `wiki_version`, `wiki_citation`, `wiki_relation`, `proposal` | 위키 이력(`wiki_version`·`wiki_citation`·`wiki_relation`)과 스키마 개정(`wiki_schema`)은 행을 추가만 합니다. 갱신하는 것은 `wiki_page`(현재 버전 번호·보호 표시·갱신 시각)와 `proposal.status`뿐입니다 [확인: `docs/DB_SPEC.md`, `docs/SPEC.md` §7.2] |
| 운영·집계 | `job`(`result_summary` = 정기 집계, `created_at`·`started_at` = 버려진 Job 판별), `chat_log`(RAG 기록·평가) | 다른 테이블과 FK가 없습니다 [확인] |
| 12 테이블 밖 | Django 기본 사용자 테이블(S01, 시드 사용자 1명), Airflow 메타데이터 DB `airflow`(따로 분리) | [확인: `backend/seeds/demo.json`, `infra/scripts/init-airflow-db.sql`] |

- **`wiki_schema.revision`**: DB에 `UNIQUE(name, revision)`이 없습니다. 대신 `POST /api/schemas/`와 대화형 스키마가 이름별 advisory lock 안에서 같은 `name`의 최대값 + 1을 정하므로 동시 생성에도 revision이 겹치지 않습니다 [확인: `backend/wiki/schema/services.py` `create_schema`, PR #11·#13].
- **FK가 아닌 JSON 참조**: `job.result_summary`의 `source_version_ids`·`failed_source_version_ids`·`wiki_version_ids`·`wiki_page_ids`·`source_document_ids`·`schema_id`, `chat_log.citations_json`의 `wiki_page_id`·`version_id`·`source_chunk_id`, `proposal.candidate_json`의 `citations[].source_chunk_id`와 `source_version_id`(Dreaming 처리 기록, → 3.10)가 있습니다. 원문·위키·스키마 행을 지우는 API가 없으므로(삭제 API는 `DELETE /api/topics/{topic_id}/`뿐) 이 참조는 끊기지 않습니다 [확인: `docs/SPEC.md` §7].

## 3.6 가공 데이터: 추천·검색·집계 결과의 항목과 생성 시점

| 가공 결과 | 과제 요소 | 저장 위치·항목 | 만드는 작업 | 생성 시점 |
| --- | --- | --- | --- | --- |
| 개념 위키 문서·버전 | 실시간 가공 | `wiki_page`(`slug`, `title`, `current_version_no`, `user_edited`), `wiki_version`(`body_md`, `sentences_json`, `change_summary`, `author_type`, `metadata_json.category`) | 컴파일 Job, Dreaming Job, 직접 편집, 제안 수락, 롤백 | 요청 시, 매일 KST 03:00 |
| 문장 출처 | 출처 무결성 | `wiki_citation`(`sentence_id`, `source_chunk_id`, `quote_text`). 코드 검증을 통과한 것만 저장합니다. `quote_text`는 LLM이 쓴 문자열이 아니라 원문에서 잘라 낸 구간이며 원문이 NFD여도 그대로 저장합니다(→ 6절 DR4) [확인: `docs/SPEC.md` §8.1] | 위와 같음 | 버전과 같은 트랜잭션 |
| 정리 규칙 개정 | 실시간 가공 | `wiki_schema`(`name`, `mode=chat`, `revision`, `rules_json`). 턴마다 새 행을 만들고 기준 스키마는 바꾸지 않습니다(→ 6절 DR14) [확인] | 대화형 스키마 턴(LLM 호출 수 → 4절(4.5)), `POST /api/schemas/` | 요청 시 |
| 내부 링크 | 추천 | `wiki_version.body_md` 안의 `[[slug\|제목]]`. 링크를 넣고 푼 최종 본문의 마커가 검증한 문장과 달라지면 그 문서는 저장하지 않습니다 [확인: `docs/SPEC.md` §8.1] | 컴파일·Dreaming 새 문서 저장 직전(FR-08) | 컴파일 시, Dreaming이 새 문서를 만들 때 |
| 문서 간 관계 | 추천 | `wiki_relation`(`target_page_id`, `relation_type`) | 컴파일(`relations`) | 버전 생성 시. 이를 보여 주는 API·화면은 없음(O04는 Could) [확인] |
| 변경 제안 | Agent 결과 | `proposal`(`reason`, `candidate_json`, `status`). `candidate_json.source_version_id`는 제안을 만든 원문 버전이며 원문별 트랜잭션 안에서 함께 기록돼 Dreaming 처리 기록이 됩니다 [확인: `docs/DB_SPEC.md` §9, `docs/SPEC.md` §8.2] | Dreaming Job | KST 03:00 |
| 모닝 브리핑 집계 | 정기 집계 | `job.result_summary`(`job_type=dreaming`): `sources_read`, `pages_updated`, `proposals_created`, `wiki_version_ids` 등 8키 [확인: `docs/DB_SPEC.md` §10] | Dreaming Job | KST 03:00 실행이 끝날 때 |
| 이슈 타임라인 | 기간 분석 | 따로 저장하지 않고 `wiki_version`, `wiki_citation`, `source_version.created_at`에서 계산합니다(→ 6절 DR16) [확인: `backend/wiki/review/services.py`, PR #14] | 버전 목록 API | 조회할 때 |
| 검색 색인 | 검색 | ES `wiki_sections`(→ 3.8) | 재색인 | 버전 저장 커밋 직후 |
| RAG 답변 | RAG | `chat_log`(`question`, `answer`, `citations_json`, `retrieval_mode`, `latency_ms`) | RAG 질의 | 요청 시 |
| 10문항 검색 비교표 | 분석 결과물 | `chat_log`의 `retrieval_mode`·`latency_ms`와 Hit@3 판정. 판정을 어디에 기록할지는 [미확인] | 3개 모드로 RAG 질의 | T24(12/16~17) |
| 수집·토픽 결과 | 반복 수집 | `job.result_summary`. collect는 `documents_collected`, `versions_created`, `source_document_ids` [확인]. topic 형식은 `docs/DB_SPEC.md` §10에 없음 [미확인] | 수집 Job, 토픽 Job | 요청 시, KST 02:00 |

## 3.7 화면 값의 출처 찾기 (저장 데이터 → 화면)

화면별 표시 값 → API 필드 → 저장 데이터 → 작업의 연결은 → 2절(2.6)이 기준입니다. 아래는 같은 연결을 저장 데이터 쪽에서 본 역인덱스입니다. 2.6과 대조해 이 표에 없는 저장 데이터에서 오는 화면 값은 없습니다 [확인].

| 저장 데이터 | 읽는 화면 (API) |
| --- | --- |
| `source_document` | S02 원문 목록(`GET /api/sources/`), S03 팝오버·S05 근거(`GET /api/chunks/{chunk_id}/`의 `document`), S08 토픽 원문, S09 근거 원문 제목·링크 |
| `source_version` | S02 `latest_version_no`(최대 `version_no`), S09 `sources[].collected_at`(= `created_at`) |
| `source_chunk` | S03 팝오버·S05 근거 원문 2~3줄(`body_text`) |
| `topic` | S08(`GET/POST /api/topics/`) |
| `wiki_schema` | S02 스키마 선택, S07 미리보기·개정 목록 |
| `wiki_page` | S03 좌측 목록·문서 머리, S04 `updated_pages[].title`, S05 `wiki_page_title`, S09 문서 선택 |
| `wiki_version` | S03 본문·내부 링크·분류, S04 `change_summary`, S06 버전 목록·Diff, S09 타임라인 |
| `wiki_citation` | S03 `[n]` 팝오버 인용문, S09 새 근거 계산 |
| `wiki_relation` | 읽는 화면 없음(조회 API 없음, O04) |
| `proposal` | S03 승인 대기 배지·S04 대기 수(건수), S05 3단 비교 |
| `job` | S02 진행·결과, S04 브리핑(`result_summary`, `finished_at`) |
| `chat_log` | S03 챗봇 이력(`GET /api/chat/logs/`), 10문항 비교표 |
| ES `wiki_sections` | S03 챗봇 출처(`POST /api/chat/`의 `citations`) |
| Django 사용자 테이블 | S01 |

## 3.8 검색 색인: Elasticsearch `wiki_sections`

| 항목 | 내용 |
| --- | --- |
| 문서 단위 | 각 `wiki_page` 최신 버전의 H2/H3 섹션 1개가 ES 문서 1건입니다 [확인: `docs/SPEC.md` §6.2]. 시드를 적재하고 재색인하면 14건입니다 [확인: 계산] |
| 검색 필드 (`text`, Nori) | `section_title`, `content` [확인] |
| 벡터 필드 | `embedding`(`dense_vector`, dims=`EMBEDDING_DIM`=768, cosine) [확인] |
| 필터 필드 (`keyword`) | `wiki_page_id`, `version_id` [확인]. `citations.source_chunk_id`도 `keyword`로 두자고 제안합니다 [가정] |
| 기간 필드 (`date`) | `citations.collected_at` 하나뿐이고 매핑 타입이 아직 없어 `date`로 하자고 제안합니다 [가정]. 검색에서 기간으로 거르라는 요구는 없고, 기간 분석(S09)은 PostgreSQL에서 합니다 [확인] |
| 표시용 필드 | `citations[]`(`source_chunk_id`, `quote_text`, `original_url`, `collected_at`)는 RAG 출처와 `search_wiki` 반환값으로 쓰입니다 [확인: `docs/SPEC.md` §6.2]. `backend/search_rag/contracts.py`의 반환 예시에는 `collected_at`이 빠져 있어 맞춰야 합니다 [확인] |
| 문서 ID | 명세에 없습니다 [미확인]. `{wiki_page_id}:{섹션 순번}`처럼 결정적인 ID를 쓰면 재색인이 겹쳐도 중복 문서가 생기지 않습니다 [가정: 제안] |
| 동기화 기준 | PostgreSQL이 SoT입니다. 버전을 쓰는 5개 경로(컴파일, 직접 편집, 롤백, 제안 수락, Dreaming 자동 반영)가 모두 `create_version`을 거치고 커밋 직후(`on_commit`) `reindex_wiki_page`를 부릅니다(→ 6절 DR9) [확인: `backend/wiki/versions.py`, PR #9]. 롤백은 대상 내용이 현재와 같아도 `rollback` 버전과 재색인을 남깁니다 [확인: PR #11]. 색인된 섹션의 `version_id`가 그 문서 현재 버전의 id와 같으면 동기화된 것입니다 |
| 삭제 처리 | 재색인할 때 같은 `wiki_page_id`의 구버전 섹션을 지우고 최신 섹션을 넣습니다 [확인: `docs/SPEC.md` §3 #13]. 그래서 새 버전에서 빠진 섹션도 색인에서 사라집니다. 위키 문서를 삭제하는 API는 없습니다 [확인] |
| 다시 만들기 | 임베딩 모델이나 차원을 바꾸거나, ES 데이터를 잃었거나, 시드를 적재한 뒤에는 모든 문서를 다시 색인해야 합니다 [확인: `docs/SPEC.md` §5]. 이를 한 번에 하는 명령이나 엔드포인트는 아직 없습니다(`job_type=reindex`는 있으나 시작하는 경로가 없음) [확인]. 그대로 두면 ES 구현 뒤 Dreaming의 후보 탐색(`search_wiki`)이 시드 위키를 찾지 못합니다 [가정]. 지금은 `search_wiki` 자체가 `NotImplementedError`라 김혜현의 DB Mock이 병합되기 전까지 Dreaming 실경로는 원문마다 실패합니다 [확인: `backend/search_rag/contracts.py`] |
| 매핑·이미지 | `docs/contracts/es_wiki_sections_mapping.json`은 아직 작성되지 않았습니다 [확인]. 로컬 환경은 ES 8.15.3에 Nori 플러그인을 넣은 이미지를 쓰지만, 운영 compose(`infra/docker-compose.prod.yml`)는 Nori가 없는 공식 이미지입니다 [확인]. OOM이 반복되면 Plan B `pgvector`로 바꾸되 계약 함수는 그대로 둡니다 [확인: `AGENTS.md` §8] |

## 3.9 장기 보관: HDFS 미사용과 대체 저장

- **결정**(→ 6절 DR2): HDFS는 쓰지 않습니다. 8GB 단일 서버에서 PostgreSQL, ES(1~2GB), Airflow, DRF가 함께 돌고 [확인: `AGENTS.md` §3], 2주 동안 쌓일 원문은 수 MB 수준이며 [가정: 계산, → 4절(4.5)], 3명이 2주 안에 운영해야 하기 때문입니다.
- **대체**: 불변 이력 테이블에 장기 이력을 두고, 매일 DB를 백업하며, Notion 이미지는 로컬에 영구 저장합니다. ES는 PostgreSQL에서 다시 만들 수 있는 색인이라 보관 대상에 넣지 않습니다(→ 3.8) [가정: 백업 제외].

| 대상 | 저장소·경로 | 날짜 기준 | 저장 형식 | 같은 날짜에 다시 만들 때 | 읽는 화면 |
| --- | --- | --- | --- | --- | --- |
| 원문 이력 | PostgreSQL `source_version`·`source_chunk`(볼륨 `postgres_data`) [확인] | `created_at`(UTC) | Markdown 스냅샷과 JSONB | 같은 `content_hash`면 행을 추가하지 않음 [확인] | S02, S03 팝오버, S09 |
| 위키 이력 | PostgreSQL `wiki_version`·`wiki_citation`·`wiki_relation` | `created_at`(UTC) | Markdown과 JSONB | 컴파일·직접 편집은 본문·분류·관계가 모두 같으면 새 버전을 만들지 않음(no-op). 롤백은 내용이 같아도 `rollback` 버전을 남김. 그 밖에는 다음 `version_no`를 추가 [확인: `docs/SPEC.md` §7.2·§8.1] | S03, S06, S09 |
| 집계 이력 | PostgreSQL `job.result_summary` | `finished_at`(UTC) | JSONB | 다시 실행하면 Job 행이 하나 더 쌓임(같은 입력의 Job이 대기·실행 중이면 그것을 재사용). 브리핑은 가장 최근 성공 1건을 보여 주므로, 같은 밤에 Dreaming을 다시 돌리면 처리할 원문이 없는 0건 결과가 브리핑이 됨 [확인: `latest_briefing`]. 이를 허용할지는 [미확인] | S04 |
| Notion 이미지 | `LOCAL_MEDIA_ROOT`(로컬 환경에서는 컨테이너 `/app/media` = 호스트 `backend/media`) [확인: `infra/docker-compose.yml`]. 운영 compose에는 아직 backend 서비스와 미디어 볼륨이 없음(T20) [확인: `infra/docker-compose.prod.yml`] | 이미지를 담은 원문 버전 | 원본 바이너리 | 파일명 규칙은 [미확인]. 블록 ID로 경로를 정하면 같은 이미지는 같은 경로에 덮어써져 `content_hash`가 바뀌지 않음 [가정: 제안] | S03(이미지가 든 원문). 서빙 경로는 [미확인] |
| DB 백업(T26, 공동) | 스크립트는 아직 없음 [확인: `infra/scripts/`]. 매일 백업하자고 제안 [가정] | 백업을 실행한 날의 UTC 날짜를 파일명에 씀 [가정] | `pg_dump` 커스텀 형식과 미디어 폴더 압축본 [가정]. 미디어를 함께 백업할지는 [미확인] | 임시 파일에 쓴 뒤 바꿔치기해 그날 마지막으로 성공한 백업 1개만 남김 [가정] | 화면에서 읽지 않음. 복구(IT09) 뒤 모든 화면이 다시 읽음 |

- arXiv PDF와 GeekNews가 가리키는 원문 기사는 보관하지 않습니다(이용 조건 → 3.2). GeekNews 요약을 `source_version`에 영구 보관해도 되는지는 [미확인: 재사용 허락]입니다.

## 3.10 누락·실패 시 처리

이 표는 실패했을 때 데이터가 어떻게 남는지를 중심으로 적습니다. 재시도 순서와 Job 상태 전이는 → 4절(4.4)이 기준입니다.

| 상황 | 처리 | 근거 |
| --- | --- | --- |
| Notion `429`·`529`·GET `5xx` | 연결 하나로 순차 호출합니다. `Retry-After`를 지키고, 지수 백오프와 지터를 넣고, 재시도 횟수에 상한을 둡니다 | [확인: Notion 문서], [가정: 상한값] |
| Notion 토큰·권한 오류(`401`·`403`) | 요청 때 드러나면 동기 `400 NOTION_AUTH_ERROR`, Job 실행 중에 드러나면 Job `failed`와 `error_message`의 `NOTION_AUTH_ERROR`로 남깁니다. 어느 쪽이든 토큰 값은 남기지 않습니다. `403`은 Free 플랜의 블록 한도 때문일 수도 있습니다 | [확인: `api_examples.json`, `docs/SPEC.md` §5, `docs/CONVENTIONS.md` §3, Notion 문서] |
| Notion 이미지 URL 만료(1시간) | 같은 Job 안에서 다시 조회해 저장합니다. 그래도 실패하면 그 페이지는 새 버전을 만들지 않고 다음 실행에서 다시 시도합니다. 불변 버전에 깨진 이미지를 남기지 않기 위함입니다 | [확인: 만료], [가정: 처리] |
| arXiv·피드 응답 실패 | 토픽 Job이 실패하면 DAG가 예외를 내고 Airflow가 1회 재시도합니다. arXiv API가 막히면 D4 RSS로 대신 받습니다. 하루 이틀 빠져도 다음 날 7일 창이 메웁니다 | [확인: `backend/dags/`], [가정: 대체·창] |
| 새 원문 0건 | 정상입니다(KST 일·월의 arXiv, 주말의 RSS). Dreaming은 0건 결과로 `succeeded`가 되고 S04도 0을 보여 줍니다 | [확인: 계산, `backend/wiki/services.py`] |
| 피드 범위 밖 누락(GeekNews는 약 8시간분만 담음) | 6시간 간격으로 실행하거나 누락을 받아들이는 것 중 팀이 정합니다 | [미확인] |
| 중복 수집 | UNIQUE 제약 때문에 새 행이 생기지 않습니다. 업로드는 `409 DUPLICATE_SOURCE`를 돌려줍니다 | [확인] |
| 관련 없는 원문, 같은 사건의 중복 기사 | 적재 전에 LLM 관련도·신규성 필터가 거르고(FR-04), 적재 뒤에는 Dreaming이 `relevant=false`인 원문을 무시합니다 | [확인: `docs/SPEC.md` §1 FR-04, §8.4] |
| LLM 응답 파손·거부·잘림 | 모두 `LLM_OUTPUT_INVALID`입니다. 컴파일은 재호출로도 응답 전체를 해석하지 못하면 Job이 실패하고 위키는 바뀌지 않습니다. 한 문서만 키·자료형이 틀리면 그 문서만 떼어 수리합니다. Dreaming은 그 원문만 실패합니다 | [확인: `docs/SPEC.md` §8.1, `backend/wiki/llm.py`] |
| 인용 검증 실패 | 마커가 없는 본문, 마커로 끝나지 않는 서술 줄, 링크를 넣고 푼 뒤 마커가 바뀐 본문도 실패로 봅니다. 수리는 한 번뿐이고 수리가 깨져도 이미 통과한 문서는 저장합니다. 끝내 실패한 문서는 `failed_pages`에 남기고 이전 승인본을 유지하며, 통과 0건이면 Job이 `CITATION_VERIFICATION_FAILED`입니다(→ 6절 DR5). Dreaming은 수리 뒤에도 실패하거나 붙인 문장이 마커로 다시 읽히지 않으면 그 원문을 반영하지 않습니다. 호출 상한은 → 4절(4.5) | [확인: `docs/SPEC.md` §8.1·§8.2] |
| Dreaming 일부 원문 실패 | 원문 하나가 트랜잭션 하나라 실패한 원문은 인용·제안을 남기지 않고(Job 집계의 `failed_source_version_ids`에만 기록), 다음 실행에서 다시 고릅니다. 처리할 원문이 있었는데 성공 0건이면 Job이 실패합니다 | [확인: `docs/SPEC.md` §8.2] |
| DAG가 꺼져 있거나 하룻밤을 건너뜀 | 로컬 환경은 DAG가 일시정지 상태로 생성되므로 직접 켜야 합니다. `catchup=False`라 건너뛴 밤을 소급 실행하지 않지만, Dreaming은 문서별 최신 버전 중 처리하지 않은 것을 모두 고르므로 다음 실행이 밀린 원문을 처리합니다. 밀린 사이 같은 문서에 v1·v2가 쌓였으면 v2만 고르고, v1은 처리 전이라 v1과 같은 문단도 빼지 않고 v2 전체를 대조합니다(이미 처리한 이전 버전과 같은 문단만 뺌) | [확인: `infra/docker-compose.yml`, `backend/dags/`, `backend/wiki/services.py` `select_sources`·`_new_chunks`] |
| 워커 재시작으로 남은 `queued`·`running` Job | 같은 `job_type`·`input_hash`로 다시 시작할 때 10분 넘게 `queued`이거나 2시간 넘게 `running`인 Job을 `failed`(`INTERNAL_ERROR`)로 정리하고 새 Job을 시작합니다. 조회·정리·생성은 advisory lock으로 묶여 동시 요청도 Job 하나만 만듭니다(컴파일·Dreaming 공통). 다시 요청하지 않으면 그 행은 그대로 남습니다. Dreaming이 도중에 멈춰도 커밋한 원문은 인용이나 `candidate_json.source_version_id`로 처리 기록이 남아 같은 제안이 다시 생기지 않습니다(노이즈 원문은 다시 판정만 함) | [확인: `backend/wiki/jobs.py`(PR #10), `docs/DB_SPEC.md` §10, `docs/SPEC.md` §5·§8.2] |
| 토픽 삭제 | 이미 모은 원문은 남고 `source_document.topic_id`만 NULL이 됩니다. 그래서 S08에서 그 토픽의 원문으로 묶이지 않습니다 | [확인: `backend/collector/models.py` `on_delete=SET_NULL`] |
| Job 실패를 알리는 수단 | DAG task가 재시도까지 실패하면 `on_failure_callback`이 `ALERT_WEBHOOK_URL`(Slack·Discord 웹훅)로 알립니다. URL이 비어 있으면 보내지 않습니다. 브리핑은 최근 성공한 Job만 보여 주므로 실패한 밤은 화면에 드러나지 않습니다 | [확인: `docs/SPEC.md` §5, `backend/dags/internal_api.py`, PR #18] |
| 재색인 실패 | 로그만 남기고 요청은 성공으로 처리합니다(→ 6절 DR9). 위키는 PostgreSQL 기준으로 맞고, ES는 다음 재색인까지 옛 내용을 보여 줍니다 | [확인: `backend/wiki/versions.py`] |
| ES OOM 반복 | Plan B로 ES를 내리고 `pgvector`로 바꿉니다. 전환 스위치는 `.env.example`의 `SEARCH_BACKEND`(현재 `elasticsearch`)이고 `pgvector` 값은 아직 구현 전입니다 | [확인: `docs/PLAN.md` §4, `.env.example`], [가정: 전환 값] |
| DB 손실 | 최근 백업으로 복구한 뒤 전체를 재색인하고 미디어를 복원합니다(IT09) | [가정] |
| 원천에서 삭제·철회(Notion 휴지통, arXiv 철회) | 기존 버전과 인용은 그대로 두고 새 버전을 만들지 않습니다 | [가정] |
