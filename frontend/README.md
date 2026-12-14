# `frontend/` 인계 노트 (소유: 김혜현, MVP 1 구현: 홍석진)

12/14 MVP 1 시연 일정을 맞추려고 홍석진이 김혜현의 디자인 초안(`Wikify-Workspace` 빌드본)을 바탕으로 화면을 구현했습니다(AGENTS.md §2.4). 초안의 스타일시트와 표지 그림을 그대로 가져왔고, 초안에 없던 화면도 같은 클래스·색 변수로 만들었습니다.

## 1. 실행

```bash
cd frontend && npm install
npm run dev            # http://localhost:5173, /api는 vite 프록시로 http://127.0.0.1:8000에 전달
```

- 프록시 대상은 `VITE_API_PROXY_TARGET`로 바꿉니다(Docker Compose에서는 `http://backend:8000`).
- Vite는 저장소 루트 `.env`를 읽습니다(`envDir: ".."`). 화면이 쓰는 변수는 `VITE_GOOGLE_OAUTH_CLIENT_ID` 하나입니다. Mock API 모드는 없습니다. 화면은 처음부터 실제 API를 부릅니다.
- 백엔드를 `DEV_BYPASS_AUTH=true`로 띄우면 로그인 없이 들어가고, 로그인 화면의 "데모 모드로 들어가기"도 여기로 갑니다.
- 검사: `npm run lint`, `npx prettier --check src`, `npx vite build`

## 2. 화면과 파일

| 화면 | 경로 | 파일 |
| --- | --- | --- |
| S01 로그인 | `/login`, `/auth/google/callback` | `views/LoginView.vue`, `views/AuthCallbackView.vue`, `components/LoginCard.vue` |
| S02 원문 등록·목록·컴파일 | `/sources` | `views/SourcesView.vue`, `components/SourceAddForm.vue`, `components/SourceJobProgress.vue` |
| S03 워크스페이스(목록·본문·출처 노트·편집) | `/wiki/:slug?` | `views/WorkspaceView.vue`, `components/LibraryNav.vue`, `WikiReader.vue`, `CitationInspector.vue`, `WikiEditor.vue` |
| S04 모닝 브리핑(S03 본문 위) | 〃 | `components/BriefingCard.vue` |
| S03 우측 챗봇(질문하기 탭) | 〃 | `components/ChatPanel.vue` |
| S05 제안 검수 | `/proposals` | `views/ProposalsView.vue` |
| S06 버전 Diff·롤백 + S09 타임라인 | `/wiki/:slug/history` | `views/VersionsView.vue` |
| S08 관심 토픽 | `/topics` | `views/TopicsView.vue` |

공용 모듈:
- `api/client.js`: `api()`(401이면 로그인으로), `waitForJob()`(2.5초 폴링), `errorText()`(오류 문구), 세션 저장
- `stores/pages.js`: 문서 목록·승인 대기 배지·slug 해석
- `lib/markdown.js`: 본문 렌더링. markdown-it `html: false`이고, `[[slug|제목]]`과 출처 마커 `[n]`을 백엔드와 같은 정규식으로 바꿉니다
- `lib/format.js`: KST 날짜 표시
- `components/AppShell.vue`: 좌측 레일과 툴바 틀
- `styles/wikify.css`: 초안의 전역 스타일

## 3. 지킬 것

- API 필드명은 그대로(snake_case) 씁니다. 응답 예시는 `docs/contracts/api_examples.json`입니다.
- `v-html`은 `WikiReader`(markdown.js 결과)와 `VersionsView`(diff2html 결과)에만 씁니다. 수집한 데이터로 만드는 링크는 `http(s)`만 허용합니다.
- 에디터는 CodeMirror 6, Diff는 diff2html입니다(AGENTS.md §3). CodeMirror는 편집을 누를 때만 내려받습니다.
- 챗봇 답의 `[n]`은 응답 `citations[n-1]`입니다(SPEC §7.3).
- 본문 이미지는 수집기가 저장한 `/media/`만 그립니다(`lib/markdown.js`). 본문은 수집한 글을 LLM이 옮긴 것이라 외부 이미지 주소는 열람 사실을 밖으로 보냅니다.
- Job 폴링(`waitForJob`)은 화면을 떠날 때 `AbortSignal`로 멈추고, 10분이 지나면 안내 문구로 끝납니다. 새 화면에서 쓸 때도 `signal`을 넘깁니다.

## 4. 남은 일 (김혜현)

1. 좁은 화면(920px 이하)에서 문서 목록·출처 노트·챗봇을 여는 시트. 지금은 메뉴만 하단 막대로 나오고, 목록과 우측 패널은 숨겨집니다.
2. S07 대화형 스키마 화면, LLM 설정 화면(`/api/llm-settings/`). 지금은 `/api/docs/`로만 다룹니다.
3. 50건이 넘는 목록의 다음 페이지. 원문·토픽·버전 목록(`shortcut:` 주석)과 문서·제안 목록이 첫 페이지만 읽습니다.
4. 프론트엔드 테스트 러너. 시연 대본 E2E는 Playwright 스크립트로 2~10행을 확인했지만 저장소에는 없습니다.
