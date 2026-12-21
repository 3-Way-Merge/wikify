# `frontend/` 인계 노트 (소유: 김혜현, MVP 1 구현: 홍석진)

12/14 MVP 1 시연 일정을 맞추려고 홍석진이 김혜현의 디자인 초안(`Wikify-Workspace` 빌드본)을 바탕으로 화면을 구현했고(AGENTS.md §2.4), M4에서 데스크톱 앱에 맞춰 화면 전체를 하나의 디자인 시스템(`styles/wikify.css`)으로 다시 짰습니다. 초안의 스타일시트와 표지 그림은 더 쓰지 않습니다.

## 1. 실행

```bash
cd frontend && npm install
npm run dev            # http://localhost:5173, /api는 vite 프록시로 http://127.0.0.1:8000에 전달
```

- 프록시 대상은 `VITE_API_PROXY_TARGET`로 바꿉니다(기본값 `http://127.0.0.1:8000`).
- Vite는 저장소 루트 `.env`를 읽습니다(`envDir: ".."`). 화면이 쓰는 변수는 `VITE_GOOGLE_OAUTH_CLIENT_ID` 하나입니다. Mock API 모드는 없습니다. 화면은 처음부터 실제 API를 부릅니다.
- 백엔드를 `DEV_BYPASS_AUTH=true`로 띄우면 로그인 없이 들어가고, 로그인 화면의 "데모 모드로 들어가기"도 여기로 갑니다.
- 검사: `npm run lint`, `npm run build`

## 2. 화면과 파일

| 화면 | 경로 | 파일 |
| --- | --- | --- |
| S01 로그인 | `/login`, `/auth/google/callback` | `views/LoginView.vue`, `views/AuthCallbackView.vue`, `components/LoginCard.vue` |
| S02 원문 목록·등록(우측 패널)·컴파일 | `/sources` | `views/SourcesView.vue`, `components/SourceAddForm.vue`, `components/SourceJobProgress.vue` |
| S03 워크스페이스(목록·본문·출처 패널·편집) | `/wiki/:slug?` | `views/WorkspaceView.vue`, `components/LibraryNav.vue`, `WikiReader.vue`, `CitationInspector.vue`, `WikiEditor.vue` |
| S04 모닝 브리핑(S03 본문 위) | 〃 | `components/BriefingCard.vue` |
| S03 우측 챗봇(질문 패널) | 〃 | `components/ChatPanel.vue` |
| S05 제안 검수 | `/proposals` | `views/ProposalsView.vue` |
| S06 버전 Diff·롤백 + S09 타임라인 | `/wiki/:slug/history` | `views/VersionsView.vue` |
| S08 관심 토픽 | `/topics` | `views/TopicsView.vue` |

공용 모듈:
- `api/client.js`: `api()`(401이면 로그인으로), `waitForJob()`(2.5초 폴링), `errorText()`(오류 문구), 세션 저장
- `stores/pages.js`: 문서 목록·승인 대기 배지·slug 해석
- `lib/markdown.js`: 본문 렌더링. markdown-it `html: false`이고, `[[slug|제목]]`과 출처 마커 `[^n]`을 백엔드와 같은 정규식으로 `[n]` 버튼으로 바꿉니다
- `lib/format.js`: KST 날짜 표시
- `components/AppShell.vue`: 접는 사이드바, 한 줄 상단 바, 본문, 필요할 때만 여는 우측 패널(`#panel` 슬롯 + `panel-open`)의 틀. 창은 `100dvh`로 고정하고 영역마다 따로 스크롤합니다
- `styles/wikify.css`: 전역 디자인 시스템(토큰, 앱 틀, 버튼·폼 같은 공용 부품, 본문 타이포, CodeMirror·diff2html 덮어쓰기)

## 3. 지킬 것

- API 필드명은 그대로(snake_case) 씁니다. API 계약은 `docs/SPEC.md`가 기준입니다.
- `v-html`은 `WikiReader`(markdown.js 결과)와 `VersionsView`·`ProposalsView`(diff2html 결과)에만 씁니다. 수집한 데이터로 만드는 링크는 `http(s)`만 허용합니다.
- 에디터는 CodeMirror 6, Diff는 diff2html입니다(AGENTS.md §3). CodeMirror는 편집을 누를 때만 내려받습니다.
- 챗봇 답의 `[n]`은 응답 `citations[n-1]`입니다(`docs/SPEC.md` 참조).
- 본문 이미지는 수집기가 저장한 `/media/`만 그립니다(`lib/markdown.js`). 본문은 수집한 글을 LLM이 옮긴 것이라 외부 이미지 주소는 열람 사실을 밖으로 보냅니다.
- 색·간격은 `styles/wikify.css`의 토큰만 씁니다(컴포넌트 scoped 스타일에 색 값을 직접 쓰지 않습니다). 화면마다 스크롤 영역은 `<main class="page">` 하나이고, 본문 열은 `.doc`(720px)입니다.
- Job 폴링(`waitForJob`)은 화면을 떠날 때 `AbortSignal`로 멈추고, 10분이 지나면 안내 문구로 끝납니다. 새 화면에서 쓸 때도 `signal`을 넘깁니다.

## 4. 남은 일 (김혜현)

1. 휴대폰 폭 전용 배치. 데스크톱 앱 기준으로 다시 짜면서 하단 메뉴 막대를 없앴습니다. 1280px 미만에서는 우측 패널이, 920px 미만에서는 사이드바가 본문 위에 뜨는 서랍이 됩니다.
2. LLM 키 설정은 `.env` 단일 경로로 단순화했고(`/api/llm-settings/` 제거), 스키마 관리 API는 `GET/POST /api/schemas/`를 씁니다.
3. 50건이 넘는 목록의 다음 페이지. 원문·토픽·버전 목록(`shortcut:` 주석)과 문서·제안 목록이 첫 페이지만 읽습니다.
4. 프론트엔드 테스트 러너. 시연 대본 E2E는 Playwright 스크립트로 2~10행을 확인했지만 저장소에는 없습니다.
