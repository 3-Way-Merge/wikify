<script setup>
// S03 우측 패널의 출처 기반 RAG 챗봇 (FR-19) + 채팅 주제 조사(.md 원문 초안 생성).
// 답변의 [n]을 누르면 open-citation, 저장한 원문을 바로 반영하면 run-dreaming을 올린다.
import { computed, nextTick, onMounted, onUnmounted, ref } from "vue";
import { useRouter } from "vue-router";
import {
  ArrowUp,
  Check,
  Copy,
  Download,
  FilePlus2,
  Globe,
  LoaderCircle,
  Plus,
  X,
} from "lucide-vue-next";
import { api, ApiError, errorText, waitForJob } from "@/api/client";
import { renderMarkdown } from "@/lib/markdown";
import { usePagesStore } from "@/stores/pages";

const emit = defineEmits(["open-citation", "run-dreaming"]);
const pages = usePagesStore();
const router = useRouter();

// 원문 주소는 수집한 데이터라 http(s)만 링크로 만든다 (javascript: 등 차단)
const httpUrl = (url) => (/^https?:\/\//i.test(url || "") ? url : null);
const pageTitle = (id) => pages.pages.find((p) => p.id === id)?.title;

// 근거 부족 보류 문구 (docs/SPEC.md §4.3)
const HOLD_ANSWER = "현재 위키에서 근거를 찾지 못했습니다.";
const UNAVAILABLE = "AI 서비스에 연결할 수 없습니다. 잠시 뒤 다시 시도하세요.";
const HISTORY_SIZE = 5;
const RESEARCH_TOPIC_LIMIT = 500;

const exchanges = ref([]);
const question = ref("");
const log = ref(null);
const input = ref(null);
const mode = ref("chat"); // chat | research
const useWebSearch = ref(true);
const toolsOpen = ref(false);
// Python/DRF와 같이 유니코드 코드 포인트로 세어 이모지도 한 글자로 취급한다.
const researchLength = computed(() => [...question.value.trim()].length);
const researchTooLong = computed(
  () => mode.value === "research" && researchLength.value > RESEARCH_TOPIC_LIMIT
);
const researchLengthMessage = computed(() =>
  researchTooLong.value
    ? `조사 주제는 ${RESEARCH_TOPIC_LIMIT}자 이하로 줄여 주세요. 현재 ${researchLength.value}자입니다.`
    : ""
);
let sessionId = crypto.randomUUID();
const busy = computed(() => exchanges.value.some((item) => item.pending || item.saving));
let localSeq = 0;

const leaving = new AbortController();
onUnmounted(() => leaving.abort());

onMounted(async () => {
  try {
    const data = await api("/chat/logs/");
    // 계약이 목록 순서를 정하지 않아 생성 시각으로 정렬해 최근 몇 건만 오래된 순으로 둔다
    const recent = [...data.results]
      .sort((a, b) => a.created_at.localeCompare(b.created_at))
      .slice(-HISTORY_SIZE)
      .map((entry) => ({
        key: entry.id,
        kind: "chat",
        question: entry.question,
        answer: entry.answer,
        citations: entry.citations_json ?? [], // DB 컬럼이 NULL 허용이다
        latency_ms: entry.latency_ms,
        pending: false,
        error: "",
      }));
    exchanges.value = [...recent, ...exchanges.value];
    scrollToLatest();
  } catch {
    // 이력을 못 불러와도 새 질문은 할 수 있다
  }
});

// "[n]"을 기준으로 나눈다. 캡처 그룹 덕분에 홀수 칸이 인용 번호다
const answerParts = (answer) => answer.split(/\[(\d+)\]/);

function openCitation({ wiki_page_id, section_title, source_chunk_id }) {
  emit("open-citation", { wiki_page_id, section_title, source_chunk_id });
}

// 입력 칸은 패널 아래에 고정돼 있으므로 대화 영역만 맨 아래로 내린다
function scrollToLatest() {
  nextTick(() => log.value?.scrollTo(0, log.value.scrollHeight));
}

function enableResearchMode() {
  mode.value = "research";
  toolsOpen.value = false;
  nextTick(() => input.value?.focus());
}

function disableResearchMode() {
  mode.value = "chat";
  toolsOpen.value = false;
  nextTick(() => input.value?.focus());
}

async function ask(item) {
  item.pending = true;
  item.error = "";
  scrollToLatest();
  try {
    const res = await api("/chat/", {
      method: "POST",
      body: {
        question: item.question,
        retrieval_mode: "hybrid",
        session_id: sessionId,
      },
    });
    item.answer = res.answer;
    item.citations = res.citations;
    item.latency_ms = res.latency_ms;
  } catch (err) {
    item.error = err instanceof ApiError && err.status !== 503 ? err.message : UNAVAILABLE;
  } finally {
    item.pending = false;
    scrollToLatest();
  }
}

async function runResearch(item) {
  item.pending = true;
  item.error = "";
  item.draft = null;
  item.saved = null;
  item.saveError = "";
  scrollToLatest();
  try {
    const accepted = await api("/sources/research/", {
      method: "POST",
      body: {
        topic: item.question,
        use_web_search: item.useWebSearch,
      },
    });
    const job = await waitForJob(accepted.job_id, () => {}, leaving.signal);
    if (job.status === "failed") {
      item.error = (job.error_message || "초안 생성에 실패했습니다.").replace(/^[A-Z_]+: /, "");
      return;
    }
    const s = await api(`/sources/research/${job.result_summary.draft_id}/`);
    item.draft = {
      title: s.title,
      filename: s.filename,
      summary: s.summary,
      body_md: s.body_md,
      web_search_requested: s.web_search_requested,
      web_search_used: s.web_search_used,
      sources: s.sources || [],
    };
  } catch (err) {
    if (err?.name === "AbortError") return;
    item.error = err instanceof ApiError && err.status !== 503 ? errorText(err) : UNAVAILABLE;
  } finally {
    item.pending = false;
    scrollToLatest();
  }
}

function startResearch(topicText, withWeb = true) {
  if (busy.value) return;
  const text = topicText.trim();
  if (!text) return;
  if ([...text].length > RESEARCH_TOPIC_LIMIT) {
    question.value = text;
    useWebSearch.value = withWeb;
    enableResearchMode();
    return;
  }
  exchanges.value.push({
    key: `draft-${++localSeq}`,
    kind: "draft",
    question: text,
    useWebSearch: withWeb,
    draft: null,
    editing: false,
    copied: false,
    saving: false,
    saved: null,
    saveError: "",
    pending: false,
    error: "",
  });
  runResearch(exchanges.value.at(-1));
}

function send() {
  const text = question.value.trim();
  if (!text || busy.value || researchTooLong.value) return;
  question.value = "";
  toolsOpen.value = false;
  if (mode.value === "research") {
    startResearch(text, useWebSearch.value);
    return;
  }
  exchanges.value.push({
    key: `local-${++localSeq}`,
    kind: "chat",
    question: text,
    answer: "",
    citations: [],
    latency_ms: null,
    pending: false,
    error: "",
  });
  ask(exchanges.value.at(-1));
}

function fullMarkdown(draft) {
  const body = (draft.body_md || "").trim();
  return body.startsWith("# ") ? `${body}\n` : `# ${draft.title.trim()}\n\n${body}\n`;
}

async function copyMarkdown(item) {
  if (!item.draft) return;
  try {
    await navigator.clipboard.writeText(fullMarkdown(item.draft));
    item.copied = true;
    setTimeout(() => (item.copied = false), 2000);
  } catch {
    item.saveError = "클립보드에 복사하지 못했습니다. 편집을 열어 직접 복사하세요.";
  }
}

function downloadFilename(draft) {
  const stem = (draft.title || "")
    .replace(/[\\/:*?"<>|\x00-\x1f\x7f]/g, " ")
    .trim()
    .split(/\s+/)
    .join("-")
    .slice(0, 60)
    .replace(/^[.-]+|[.-]+$/g, "");
  return `${stem || draft.filename?.replace(/\.md$/i, "") || "research-note"}.md`;
}

function downloadMarkdown(item) {
  if (!item.draft) return;
  const blob = new Blob([fullMarkdown(item.draft)], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = downloadFilename(item.draft);
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function saveAsSource(item) {
  if (!item.draft || item.saving) return;
  const title = item.draft.title.trim();
  const text = item.draft.body_md.trim();
  if (!title || !text) {
    item.saveError = "제목과 본문을 입력해야 원문으로 추가할 수 있습니다.";
    return;
  }
  item.saving = true;
  item.saveError = "";
  try {
    const accepted = await api("/sources/upload/", {
      method: "POST",
      body: { source_type: "text", title, text },
    });
    const job = await waitForJob(accepted.job_id, () => {}, leaving.signal);
    if (job.status === "failed") {
      item.saveError = (job.error_message || "원문 등록에 실패했습니다.").replace(/^[A-Z_]+: /, "");
      return;
    }
    const documentId = job.result_summary?.source_document_ids?.[0] || null;
    item.editing = false;
    item.saved = { documentId, duplicate: false };
  } catch (err) {
    if (err?.name === "AbortError") return;
    if (err instanceof ApiError && err.code === "DUPLICATE_SOURCE") {
      item.editing = false;
      item.saved = { documentId: err.detail?.document_id || null, duplicate: true };
    } else {
      item.saveError = errorText(err);
    }
  } finally {
    item.saving = false;
    scrollToLatest();
  }
}

function openInSources(documentId) {
  router.push({
    name: "sources",
    state: documentId ? { picked: [documentId] } : undefined,
  });
}

function newChat() {
  exchanges.value = [];
  sessionId = crypto.randomUUID();
  mode.value = "chat";
  toolsOpen.value = false;
  input.value?.focus();
}

function onEnter(event) {
  // 한글 조합 중 Enter는 글자 확정이라 보내지 않는다 (Safari는 keyCode 229로만 알린다)
  if (event.isComposing || event.keyCode === 229) return;
  event.preventDefault();
  send();
}
</script>

<template>
  <div class="chat">
    <div ref="log" class="panel-scroll">
      <p v-if="!exchanges.length" class="empty">
        위키에 정리된 내용으로만 답합니다. 답변의 번호를 누르면 근거 섹션으로 이동합니다. 위키에
        없는 주제는 <strong>+</strong> 버튼으로 웹 조사해 마크다운 원문으로 추가할 수 있습니다.
      </p>
      <div class="chat-log" role="log" aria-label="질문과 답변">
        <article v-for="item in exchanges" :key="item.key" class="exchange">
          <p class="question">
            <span v-if="item.kind === 'draft'" class="mode-tag">원문 초안</span>
            {{ item.question }}
          </p>

          <template v-if="item.kind === 'draft'">
            <p v-if="item.pending" class="pending" role="status">
              <LoaderCircle :size="14" class="spin" aria-hidden="true" />
              {{
                item.useWebSearch
                  ? "웹 자료를 조사하고 마크다운 초안을 작성하는 중…"
                  : "마크다운 초안을 작성하는 중…"
              }}
            </p>
            <div v-else-if="item.error" class="save-error" role="alert">
              {{ item.error }}
              <button type="button" class="link" :disabled="busy" @click="runResearch(item)">
                다시 시도
              </button>
            </div>
            <section v-else-if="item.draft" class="draft-card" aria-label="생성된 마크다운 원문">
              <header class="draft-head">
                <div class="draft-title-wrap">
                  <strong v-if="!item.editing">{{ item.draft.title }}</strong>
                  <span class="draft-meta">
                    <template v-if="item.draft.web_search_used">
                      웹 참고 {{ item.draft.sources.length }}건
                    </template>
                    <template v-else-if="item.draft.web_search_requested">
                      웹 검색 결과 없음 · 모델 지식 기반
                    </template>
                    <template v-else>모델 지식 기반</template>
                    · {{ item.draft.filename }}
                  </span>
                </div>
                <button
                  v-if="!item.saved"
                  type="button"
                  class="link"
                  :disabled="item.saving"
                  @click="item.editing = !item.editing"
                >
                  {{ item.editing ? "미리보기" : "편집" }}
                </button>
              </header>

              <p v-if="item.draft.summary && !item.editing" class="draft-summary">
                {{ item.draft.summary }}
              </p>

              <div v-if="item.editing" class="draft-edit">
                <label>
                  제목
                  <input v-model="item.draft.title" type="text" maxlength="500" />
                </label>
                <label>
                  Markdown 본문
                  <textarea v-model="item.draft.body_md" rows="10"></textarea>
                </label>
              </div>
              <!-- eslint-disable vue/no-v-html -- lib/markdown.js가 html:false로 만든다 -->
              <div
                v-else
                class="draft-preview prose"
                v-html="renderMarkdown(item.draft.body_md)"
              ></div>
              <!-- eslint-enable vue/no-v-html -->

              <ul v-if="item.draft.sources.length" class="draft-sources" aria-label="참고 출처">
                <li v-for="(src, idx) in item.draft.sources" :key="idx">
                  <a
                    v-if="httpUrl(src.url)"
                    class="link"
                    :href="httpUrl(src.url)"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {{ src.title }}
                  </a>
                  <span v-else>{{ src.title }}</span>
                </li>
              </ul>

              <p v-if="item.saveError" class="save-error" role="alert">{{ item.saveError }}</p>

              <div v-if="item.saved" class="draft-saved" role="status">
                <p>
                  {{
                    item.saved.duplicate
                      ? "이미 같은 내용의 원문이 등록되어 있습니다."
                      : "원문으로 추가했습니다."
                  }}
                </p>
                <div class="draft-saved-links">
                  <button type="button" class="link" @click="openInSources(item.saved.documentId)">
                    원문에서 위키 만들기
                  </button>
                  <button
                    v-if="!item.saved.duplicate"
                    type="button"
                    class="link"
                    @click="emit('run-dreaming')"
                  >
                    Dreaming으로 반영
                  </button>
                </div>
              </div>

              <div class="draft-actions">
                <button
                  v-if="!item.saved"
                  type="button"
                  class="btn btn-primary"
                  :disabled="item.saving"
                  @click="saveAsSource(item)"
                >
                  <LoaderCircle v-if="item.saving" :size="14" class="spin" aria-hidden="true" />
                  <FilePlus2 v-else :size="14" aria-hidden="true" />
                  {{ item.saving ? "추가 중…" : "원문으로 추가" }}
                </button>
                <button type="button" class="btn" @click="copyMarkdown(item)">
                  <Check v-if="item.copied" :size="14" aria-hidden="true" />
                  <Copy v-else :size="14" aria-hidden="true" />
                  {{ item.copied ? "복사됨" : ".md 복사" }}
                </button>
                <button type="button" class="btn" @click="downloadMarkdown(item)">
                  <Download :size="14" aria-hidden="true" />
                  .md 저장
                </button>
              </div>
            </section>
          </template>

          <template v-else>
            <p v-if="item.pending" class="pending" role="status">
              <LoaderCircle :size="14" class="spin" aria-hidden="true" />
              위키에서 근거를 찾는 중…
            </p>
            <div v-else-if="item.error" class="save-error" role="alert">
              {{ item.error }}
              <button type="button" class="link" :disabled="busy" @click="ask(item)">
                다시 시도
              </button>
            </div>
            <div v-else-if="item.answer === HOLD_ANSWER" class="hold-wrap">
              <p class="hold">{{ item.answer }}</p>
              <button
                type="button"
                class="btn btn-outline hold-action"
                :disabled="busy"
                @click="startResearch(item.question, true)"
              >
                <Globe :size="14" aria-hidden="true" />
                웹 조사해 원문 초안 만들기
              </button>
            </div>
            <template v-else>
              <p class="answer">
                <template v-for="(part, i) in answerParts(item.answer)" :key="i">
                  <button
                    v-if="i % 2 && item.citations[part - 1]"
                    type="button"
                    class="cite"
                    :aria-label="`출처 ${part}: ${item.citations[part - 1].section_title}`"
                    @click="openCitation(item.citations[part - 1])"
                  >
                    [{{ part }}]
                  </button>
                  <template v-else>{{ i % 2 ? `[${part}]` : part }}</template>
                </template>
              </p>
              <ol v-if="item.citations.length" class="sections" aria-label="근거 섹션">
                <li v-for="(citation, n) in item.citations" :key="n">
                  <span>
                    <template v-if="pageTitle(citation.wiki_page_id)">
                      {{ pageTitle(citation.wiki_page_id) }} /
                    </template>
                    {{ citation.section_title }}
                  </span>
                  <a
                    v-if="httpUrl(citation.original_url)"
                    class="link"
                    :href="httpUrl(citation.original_url)"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    원문 열기
                  </a>
                </li>
              </ol>
            </template>
            <small v-if="!item.pending && item.latency_ms != null" class="latency">
              {{ (item.latency_ms / 1000).toFixed(1) }}초
            </small>
          </template>
        </article>
      </div>
    </div>
    <div class="chat-actions">
      <div v-if="mode === 'research'" class="mode-pill">
        <Globe :size="13" aria-hidden="true" />
        <span>원문 초안 만들기</span>
        <label class="web-toggle">
          <input v-model="useWebSearch" type="checkbox" :disabled="busy" />
          웹 검색
        </label>
        <button
          type="button"
          class="pill-close"
          aria-label="원문 초안 모드 끄기"
          @click="disableResearchMode"
        >
          <X :size="13" />
        </button>
      </div>
      <button type="button" class="btn" :disabled="busy || !exchanges.length" @click="newChat">
        새 대화
      </button>
    </div>
    <div v-if="toolsOpen" class="tool-menu" role="menu" aria-label="채팅 도구">
      <button
        type="button"
        role="menuitem"
        class="tool-item"
        @click="mode === 'research' ? disableResearchMode() : enableResearchMode()"
      >
        <Globe :size="15" aria-hidden="true" />
        <span>
          <strong>웹 조사로 원문 만들기 (.md)</strong>
          <small>주제를 조사해 마크다운 초안을 만들고 원문으로 추가합니다.</small>
        </span>
      </button>
    </div>
    <form class="composer" @submit.prevent="send">
      <button
        type="button"
        class="btn btn-icon tool-btn"
        :aria-expanded="toolsOpen"
        :aria-pressed="mode === 'research'"
        aria-label="도구 추가"
        title="웹 조사로 원문 만들기"
        @click="toolsOpen = !toolsOpen"
      >
        <Plus :size="16" />
      </button>
      <textarea
        ref="input"
        v-model="question"
        rows="2"
        :aria-invalid="researchTooLong || undefined"
        :aria-describedby="researchTooLong ? 'research-length-error' : undefined"
        :aria-label="mode === 'research' ? '정리할 주제 입력' : '위키에 질문하기'"
        :placeholder="
          mode === 'research' ? '정리할 주제를 입력하세요 (예: HDFS 정리해줘)' : '위키에 질문하기'
        "
        @keydown.enter.exact="onEnter"
      ></textarea>
      <button
        class="btn btn-primary send"
        type="submit"
        aria-label="보내기"
        :disabled="busy || !question.trim() || researchTooLong"
      >
        <ArrowUp :size="16" />
      </button>
    </form>
    <p
      v-if="researchTooLong"
      id="research-length-error"
      class="save-error length-error"
      role="alert"
    >
      {{ researchLengthMessage }}
    </p>
  </div>
</template>

<style scoped>
.chat {
  position: relative;
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
}
.chat-log {
  display: grid;
  gap: 24px;
}
.exchange {
  position: relative;
  display: grid;
  gap: 8px;
  line-height: 1.7;
  word-break: keep-all;
  overflow-wrap: anywhere;
}
/* 말풍선 대신 문서의 소제목처럼 굵은 질문, 그 아래 본문처럼 답 */
.question {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-weight: 600;
  white-space: pre-wrap;
}
.mode-tag {
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--accent-tint);
  color: var(--accent);
  font-size: 11px;
  font-weight: 600;
  line-height: 18px;
}
.answer {
  white-space: pre-line;
}
.pending {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--ink-2);
}
.hold-wrap {
  display: grid;
  gap: 8px;
  justify-items: start;
}
.hold {
  color: var(--ink-2);
}
.hold-action {
  font-size: 13px;
}
.draft-card {
  display: grid;
  gap: 10px;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--inset);
  font-size: 13px;
  line-height: 1.6;
}
.draft-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}
.draft-title-wrap {
  display: grid;
  gap: 2px;
  min-width: 0;
}
.draft-title-wrap strong {
  font-size: 14px;
  font-weight: 600;
}
.draft-meta {
  color: var(--ink-2);
  font-size: 12px;
}
.draft-summary {
  color: var(--ink-2);
}
.draft-preview {
  max-height: 280px;
  padding: 10px 12px;
  overflow: auto;
  border: 1px solid var(--hairline);
  border-radius: var(--radius);
  background: var(--canvas);
  font-size: 13px;
  line-height: 1.6;
}
.draft-preview :deep(h2) {
  margin-top: 12px;
  font-size: 14px;
}
.draft-preview :deep(h2:first-child) {
  margin-top: 0;
}
.draft-preview :deep(h3) {
  margin-top: 10px;
  font-size: 13px;
}
.draft-preview :deep(p),
.draft-preview :deep(ul),
.draft-preview :deep(ol) {
  margin-top: 6px;
}
.draft-edit {
  display: grid;
  gap: 8px;
}
.draft-edit label {
  display: grid;
  gap: 4px;
  color: var(--ink-2);
  font-size: 12px;
}
.draft-edit input,
.draft-edit textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 6px 8px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  color: var(--ink);
  background: var(--canvas);
  font: 13px/1.5 var(--mono);
}
.draft-sources {
  display: grid;
  gap: 2px;
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: 12px;
  color: var(--ink-2);
}
.draft-saved {
  display: grid;
  gap: 4px;
  padding: 8px 10px;
  border-radius: var(--radius);
  background: var(--accent-tint);
  font-size: 12px;
}
.draft-saved-links {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 12px;
}
.draft-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.sections {
  display: grid;
  gap: 4px;
  padding: 0;
  color: var(--ink-2);
  font-size: 13px;
  line-height: 20px;
  list-style: none;
  counter-reset: section;
}
.sections li {
  display: flex;
  gap: 8px;
  counter-increment: section;
}
.sections li::before {
  content: counter(section);
  flex: none;
  width: 12px;
  font-size: 12px;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
}
.sections span {
  flex: 1;
  min-width: 0;
}
.sections .link {
  flex: none;
}
/* 응답 시간은 그 문답에 손을 올리거나 초점을 줬을 때만, 다음 문답과의 여백에 보인다 */
.latency {
  position: absolute;
  top: 100%;
  right: 0;
  color: var(--ink-2);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  opacity: 0;
  transition: opacity 150ms;
}
.exchange:hover .latency,
.exchange:focus-within .latency {
  opacity: 1;
}
.chat-actions {
  display: flex;
  flex: none;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  margin: 8px 16px;
}
.mode-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-right: auto;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--accent-tint);
  color: var(--accent);
  font-size: 12px;
  font-weight: 500;
}
.web-toggle {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--ink);
  font-weight: 400;
  cursor: pointer;
}
.pill-close {
  display: inline-grid;
  place-items: center;
  padding: 2px;
  color: var(--ink-2);
}
.tool-menu {
  margin: 0 16px 8px;
  padding: 4px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--canvas);
  box-shadow: 0 4px 12px rgb(0 0 0 / 8%);
}
.tool-item {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  width: 100%;
  padding: 8px 10px;
  border-radius: 6px;
  text-align: left;
  color: var(--ink);
}
.tool-item:hover {
  background: var(--hover);
}
.tool-item span {
  display: grid;
  gap: 2px;
  min-width: 0;
}
.tool-item strong {
  font-size: 13px;
  font-weight: 600;
}
.tool-item small {
  color: var(--ink-2);
  font-size: 12px;
  line-height: 1.4;
}
.composer {
  display: flex;
  flex: none;
  align-items: flex-end;
  gap: 8px;
  margin: 0 16px 16px;
  padding: 8px 8px 8px 8px;
  border: 1px solid var(--line);
  border-radius: 8px;
}
.composer:focus-within {
  border-color: var(--accent);
  outline: 2px solid var(--accent-tint);
}
.tool-btn {
  flex: none;
  color: var(--ink-2);
}
.tool-btn[aria-pressed="true"] {
  color: var(--accent);
  background: var(--accent-tint);
}
.composer textarea {
  flex: 1;
  min-width: 0;
  padding: 4px 0;
  border: 0;
  outline: 0;
  line-height: 20px;
  resize: none;
  background: none;
}
.composer textarea::placeholder {
  color: var(--ink-2);
}
.send {
  width: 28px;
  padding: 0;
  border-radius: 50%;
}
.length-error {
  margin: -8px 16px 16px;
  font-size: 12px;
}
</style>
