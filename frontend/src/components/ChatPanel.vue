<script setup>
// S03 우측 패널의 출처 기반 RAG 챗봇 (FR-19). 답변의 [n]을 누르면 open-citation을 올린다
// payload: { wiki_page_id, section_title, source_chunk_id }
import { computed, nextTick, onMounted, ref } from "vue";
import { ArrowUp, LoaderCircle } from "lucide-vue-next";
import { api, ApiError } from "@/api/client";
import { usePagesStore } from "@/stores/pages";

const emit = defineEmits(["open-citation"]);
const pages = usePagesStore();

// 원문 주소는 수집한 데이터라 http(s)만 링크로 만든다 (javascript: 등 차단)
const httpUrl = (url) => (/^https?:\/\//i.test(url || "") ? url : null);
const pageTitle = (id) => pages.pages.find((p) => p.id === id)?.title;

// 근거 부족 보류 문구 (docs/SPEC.md §7.3)
const HOLD_ANSWER = "현재 위키에서 근거를 찾지 못했습니다.";
const UNAVAILABLE = "AI 서비스에 연결할 수 없습니다. 잠시 뒤 다시 시도하세요.";
const HISTORY_SIZE = 5;
// 서버가 4개 이상이면 400을 낸다
const CONTEXT_SIZE = 3;

const exchanges = ref([]);
const question = ref("");
const log = ref(null);
const input = ref(null);
let sessionId = crypto.randomUUID();
const busy = computed(() => exchanges.value.some((item) => item.pending));
let localSeq = 0;

onMounted(async () => {
  try {
    const data = await api("/chat/logs/");
    // 계약이 목록 순서를 정하지 않아 생성 시각으로 정렬해 최근 몇 건만 오래된 순으로 둔다
    const recent = [...data.results]
      .sort((a, b) => a.created_at.localeCompare(b.created_at))
      .slice(-HISTORY_SIZE)
      .map((log) => ({
        key: log.id,
        question: log.question,
        answer: log.answer,
        citations: log.citations_json ?? [], // DB 컬럼이 NULL 허용이다
        latency_ms: log.latency_ms,
        pending: false,
        error: "",
        restored: true, // 지난 대화라 새 질문의 맥락에 넣지 않는다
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

async function ask(item) {
  item.pending = true;
  item.error = "";
  scrollToLatest();
  // 이 문답보다 앞의, 이번 대화에서 답을 받은 문답만 맥락으로 보낸다
  const history = exchanges.value
    .slice(0, exchanges.value.indexOf(item))
    .filter((x) => !x.restored && !x.error && x.answer && x.answer !== HOLD_ANSWER)
    .slice(-CONTEXT_SIZE)
    .map((x) => ({ question: x.question, answer: x.answer }));
  try {
    const res = await api("/chat/", {
      method: "POST",
      body: {
        question: item.question,
        retrieval_mode: "hybrid",
        history,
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

function send() {
  const text = question.value.trim();
  if (!text || busy.value) return;
  question.value = "";
  exchanges.value.push({
    key: `local-${++localSeq}`,
    question: text,
    answer: "",
    citations: [],
    latency_ms: null,
    pending: false,
    error: "",
  });
  ask(exchanges.value.at(-1));
}

function newChat() {
  exchanges.value = [];
  sessionId = crypto.randomUUID();
  input.value.focus();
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
        위키에 정리된 내용으로만 답합니다. 답변의 번호를 누르면 근거 섹션으로 이동합니다.
      </p>
      <div class="chat-log" role="log" aria-label="질문과 답변">
        <article v-for="item in exchanges" :key="item.key" class="exchange">
          <p class="question">{{ item.question }}</p>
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
          <p v-else-if="item.answer === HOLD_ANSWER" class="hold">{{ item.answer }}</p>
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
        </article>
      </div>
    </div>
    <div class="chat-actions">
      <button type="button" class="btn" :disabled="busy || !exchanges.length" @click="newChat">
        새 대화
      </button>
    </div>
    <form class="composer" @submit.prevent="send">
      <textarea
        ref="input"
        v-model="question"
        rows="2"
        aria-label="위키에 질문하기"
        placeholder="위키에 질문하기"
        @keydown.enter.exact="onEnter"
      ></textarea>
      <button
        class="btn btn-primary send"
        type="submit"
        aria-label="보내기"
        :disabled="busy || !question.trim()"
      >
        <ArrowUp :size="16" />
      </button>
    </form>
  </div>
</template>

<style scoped>
.chat {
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
  font-weight: 600;
  white-space: pre-wrap;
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
.hold {
  color: var(--ink-2);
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
  justify-content: flex-end;
  margin: 8px 16px;
}
.composer {
  display: flex;
  flex: none;
  align-items: flex-end;
  gap: 8px;
  margin: 0 16px 16px;
  padding: 8px 8px 8px 12px;
  border: 1px solid var(--line);
  border-radius: 8px;
}
.composer:focus-within {
  border-color: var(--accent);
  outline: 2px solid var(--accent-tint);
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
</style>
