<script setup>
// S03 우측 "질문하기" 탭의 출처 기반 RAG 챗봇 (FR-19). 답변의 [n]을 누르면 open-citation을 올린다
// payload: { wiki_page_id, section_title, source_chunk_id }
import { computed, nextTick, onMounted, ref } from "vue";
import { LoaderCircle, SendHorizontal } from "lucide-vue-next";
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

const exchanges = ref([]);
const question = ref("");
const composer = ref(null);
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
      }));
    exchanges.value = [...recent, ...exchanges.value];
    keepComposerInView();
  } catch {
    // 이력을 못 불러와도 새 질문은 할 수 있다
  }
});

// "[n]"을 기준으로 나눈다. 캡처 그룹 덕분에 홀수 칸이 인용 번호다
const answerParts = (answer) => answer.split(/\[(\d+)\]/);

function openCitation({ wiki_page_id, section_title, source_chunk_id }) {
  emit("open-citation", { wiki_page_id, section_title, source_chunk_id });
}

function keepComposerInView() {
  nextTick(() => composer.value?.scrollIntoView({ block: "nearest" }));
}

async function ask(item) {
  item.pending = true;
  item.error = "";
  keepComposerInView();
  try {
    const res = await api("/chat/", {
      method: "POST",
      body: { question: item.question, retrieval_mode: "hybrid" },
    });
    item.answer = res.answer;
    item.citations = res.citations;
    item.latency_ms = res.latency_ms;
  } catch (err) {
    item.error = err instanceof ApiError && err.status !== 503 ? err.message : UNAVAILABLE;
  } finally {
    item.pending = false;
    keepComposerInView();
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

function onEnter(event) {
  // 한글 조합 중 Enter는 글자 확정이라 보내지 않는다 (Safari는 keyCode 229로만 알린다)
  if (event.isComposing || event.keyCode === 229) return;
  event.preventDefault();
  send();
}
</script>

<template>
  <div class="chat">
    <p v-if="!exchanges.length" class="empty">
      위키에 정리된 내용으로만 답합니다. 답변의 번호를 누르면 근거 섹션으로 이동합니다.
    </p>
    <div class="chat-log" role="log" aria-label="질문과 답변">
      <article v-for="item in exchanges" :key="item.key" class="exchange">
        <p class="question">{{ item.question }}</p>
        <p v-if="item.pending" class="pending" role="status">
          <LoaderCircle :size="15" class="spin" aria-hidden="true" />
          위키에서 근거를 찾는 중…
        </p>
        <div v-else-if="item.error" class="save-error" role="alert">
          {{ item.error }}
          <button type="button" :disabled="busy" @click="ask(item)">다시 시도</button>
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
              <template v-if="pageTitle(citation.wiki_page_id)">
                {{ pageTitle(citation.wiki_page_id) }} ›
              </template>
              {{ citation.section_title }}
              <template v-if="httpUrl(citation.original_url)">
                ·
                <a :href="httpUrl(citation.original_url)" target="_blank" rel="noopener noreferrer">
                  원문 열기
                </a>
              </template>
            </li>
          </ol>
        </template>
        <small v-if="!item.pending && item.latency_ms != null" class="latency">
          {{ (item.latency_ms / 1000).toFixed(1) }}초
        </small>
      </article>
    </div>
    <form ref="composer" class="composer" @submit.prevent="send">
      <textarea
        v-model="question"
        rows="3"
        aria-label="위키에 질문하기"
        placeholder="위키에 질문하기 (Shift+Enter 줄바꿈)"
        @keydown.enter.exact="onEnter"
      ></textarea>
      <button class="primary" type="submit" :disabled="busy || !question.trim()">
        <SendHorizontal :size="15" aria-hidden="true" />
        보내기
      </button>
    </form>
  </div>
</template>

<style scoped>
.chat {
  display: grid;
  gap: 14px;
  font-size: 14px;
}
.chat-log {
  display: grid;
  gap: 18px;
}
.exchange {
  display: grid;
  gap: 8px;
}
.question {
  justify-self: end;
  max-width: 88%;
  padding: 8px 12px;
  border-radius: 12px 12px 3px 12px;
  background: var(--blue-wash);
  color: var(--ink);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.answer {
  white-space: pre-line;
  line-height: 1.75;
  color: var(--text);
  overflow-wrap: anywhere;
  word-break: keep-all;
}
.pending {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--muted);
}
.spin {
  animation: spin 1s linear infinite;
}
@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
@media (prefers-reduced-motion: reduce) {
  .spin {
    animation: none;
  }
}
.hold {
  padding: 10px 12px;
  border-radius: var(--round);
  background: var(--rail);
  color: var(--muted);
}
.save-error {
  margin-top: 0;
}
.save-error button:disabled {
  color: var(--muted);
  cursor: default;
}
.sections {
  margin: 0;
  padding: 10px 12px 10px 30px;
  border-radius: var(--round);
  background: var(--note);
  color: #4f493e;
  font-size: 13px;
  line-height: 1.6;
}
.sections a {
  color: var(--blue);
  font-weight: 650;
}
.latency {
  color: var(--muted);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}
.composer {
  display: grid;
  gap: 8px;
}
.composer textarea {
  width: 100%;
  resize: vertical;
  min-height: 72px;
  padding: 9px 11px;
  border: 1px solid var(--line);
  border-radius: var(--round);
  background: #fff;
  font: inherit;
  color: inherit;
  line-height: 1.55;
}
.composer textarea:focus-visible {
  outline: 2px solid var(--blue);
  outline-offset: 1px;
}
.composer .primary {
  justify-self: end;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.composer .primary:disabled {
  background: var(--muted);
  cursor: default;
  opacity: 0.6;
}
</style>
