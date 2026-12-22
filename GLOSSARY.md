# Wikify 용어집

개인 원문을 출처가 달린 개념별 위키로 컴파일하고 갱신하는 서비스의 도메인 용어입니다. 필드명·엔드포인트·상태값은 [docs/SPEC.md](docs/SPEC.md)와 [docs/DB_SPEC.md](docs/DB_SPEC.md)가 기준입니다.

- **로컬 단독 실행 (Local-first)**: 개인 원문 수집·저장·컴파일·Dreaming·검색을 사용자 PC 한 대(SQLite 파일 + SQLite FTS5 검색 색인, localhost Django/Vue, Docker 불필요)에서 실행합니다. Markdown 파일이 아니라 SQLite DB가 단일 진실 공급원입니다(비교·개발용으로 Docker PostgreSQL·Elasticsearch도 지원).
- **LLM Compile**: 수집된 `SourceVersion` 청크를 `WikiSchema` 규칙대로 개념별 위키로 컴파일하고, 문장별 인용을 코드로 검증하는 1차 정제 단계입니다.
- **Dreaming**: 새로 유입된 미처리 `SourceVersion`의 변경 청크만 검색된 후보 위키, 그리고 그 원문의 이전 버전을 인용 중인 위키와 대조해, 안전한 추가(`add`)는 직접 편집한 문서에도 자동 반영하고 충돌(`replace`)·삭제(`delete`)는 `Proposal`로 격리하는 증분 갱신 단계입니다. 원문 v2가 이전 버전에서 인용한 문단을 고치거나 지우면 그 문서는 재구성(Compaction) 제안을 받습니다.
- **Compaction (문서 다듬기·재구성)**: 패치가 누적되거나 문서가 길어졌을 때 현재 위키에 연결된 `SourceChunk`만을 근거로 문서를 다시 통합하고, Diff 검수 승인을 거쳐 새 버전으로 만드는 2차 재구성 단계입니다.
- **원문 삭제 · 숨김 (`archived_at`)**: 위키가 한 번도 인용하지 않은 원문은 행을 지웁니다. 인용된 원문은 과거 버전의 출처를 지키려고, 토픽이 모은 글은 다음 수집이 되살리지 않도록 `SourceDocument.archived_at`만 찍어 숨깁니다. 숨긴 원문을 인용하던 위키 문서는 남은 원문으로 다시 구성한 Compaction 제안을 수락할 때 바뀝니다. 남은 원문이 없는 문서(고아)는 삭제할 때 고른 대로 빈 버전으로 목록에서 빼거나(`hide`) 이력째 지웁니다(`purge`, 완전 삭제).
- **Gold · Bronze**: 검색·답변 근거의 두 계층입니다. Gold는 현재 승인된 위키 섹션이고, Bronze는 컴파일 전의 원문 청크(`SourceChunk`)입니다. 챗봇은 Gold만 검색하며, Bronze 단독 검색은 비교 실험에만 씁니다.
- **별칭 (`aliases`)**: 위키 문서마다 한영 약어·다른 표기를 붙여 검색 제목 칸에 넣는 안이었으나, 실측에서 기각돼 코드에 없습니다([ADR 0007](docs/adr/0007-rag-query-optimization-and-drilldown.md) §9.2).
- **원문 드릴다운**: 위키 요약만으로 답할 수 없을 때, 검색된 위키 섹션이 인용한 `SourceChunk`만 한 번 더 읽어 답하고 인용을 코드로 다시 검증하는 2단 답변 단계입니다.
- **대화 세션 (`session_id`)**: `새 대화`를 누르기 전까지 이어진 문답 묶음입니다. `chat_log.session_id`로만 표시하며, 앞 문답은 다음 질문의 검색·답변에 쓰지 않습니다.
- **허용 폴더 (`LOCAL_SOURCE_ROOTS`) · 로컬 문서 (`local_file`)**: 서버 설정에 ID로 등록된 로컬 디렉터리에서 수집한 `.md` 원문입니다. 사용자가 명시적으로 컴파일할 때만 외부 LLM으로 전송합니다. 컴파일한 문서는 이후 변경분이 Dreaming에서 추적되고, 컴파일하지 않은 문서는 Dreaming 대상에서 제외됩니다.
