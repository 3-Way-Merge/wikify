<script setup>
// S06 버전 Diff·롤백 + S09 이슈 타임라인. Diff는 서버가 아니라 화면에서 두 body_md로 만든다.
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { createTwoFilesPatch } from "diff";
import { html as diffHtml } from "diff2html";
import "diff2html/bundles/css/diff2html.min.css";
import { ArrowLeft, ArrowRight, ChevronRight, Library } from "lucide-vue-next";
import { api, ApiError, errorText } from "@/api/client";
import { formatDate, formatDateTime } from "@/lib/format";
import { usePagesStore } from "@/stores/pages";
import AppShell from "@/components/AppShell.vue";

// wiki_version.author_type (DB_SPEC). 컴파일과 Dreaming 보강은 둘 다 llm이다
const AUTHORS = {
  llm: "AI 작성",
  user: "직접 편집",
  proposal_accept: "제안 수락",
  rollback: "되돌리기",
};

const route = useRoute();
const pages = usePagesStore();
const page = computed(() => pages.bySlug[route.params.slug]);
const versions = ref([]);
const loading = ref(false);
const error = ref("");
const notice = ref("");
const fromNo = ref(null);
const toNo = ref(null);
const rollingBack = ref(null);

const httpUrl = (url) => (/^https?:\/\//i.test(url || "") ? url : null);
const authorOf = (v) => AUTHORS[v.author_type] || v.author_type;
// 숫자 뒤 조사: 끝자리 0·3·6(영·삼·육)만 받침이 있어 "으로" (백엔드 change_summary와 같은 규칙)
const ro = (n) => ([0, 3, 6].includes(n % 10) ? "으로" : "로");

// 좁은 화면에서는 좌우 대신 위아래(line-by-line)로 비교한다
const narrowQuery = window.matchMedia("(max-width: 900px)");
const narrow = ref(narrowQuery.matches);
const onNarrow = (e) => (narrow.value = e.matches);
narrowQuery.addEventListener("change", onNarrow);
onBeforeUnmount(() => narrowQuery.removeEventListener("change", onNarrow));

async function loadVersions(pageId) {
  loading.value = true;
  try {
    // shortcut: 첫 페이지(50개)만 읽는다. 버전이 50개를 넘는 문서가 생기면 next를 따라 읽는다
    const { results } = await api(`/wiki/pages/${pageId}/versions/`);
    versions.value = results;
    toNo.value = results[0]?.version_no ?? null;
    fromNo.value = results[1]?.version_no ?? null;
  } catch (e) {
    error.value =
      e instanceof ApiError && e.status === 404 ? "문서를 찾을 수 없습니다." : errorText(e);
  } finally {
    loading.value = false;
  }
}

// 직접 주소로 들어오면 문서 목록(store)이 늦게 채워지므로 id가 생길 때 읽는다
watch(
  () => page.value?.id,
  (id) => {
    versions.value = [];
    error.value = "";
    notice.value = "";
    if (id) loadVersions(id);
  },
  { immediate: true }
);

const currentNo = computed(() => versions.value[0]?.version_no);
const byNo = computed(() => Object.fromEntries(versions.value.map((v) => [v.version_no, v])));
const withNewline = (text) => (text.endsWith("\n") ? text : `${text}\n`);
// diff2html은 줄 내용을 이스케이프한다. 파일 이름도 고정 문구만 넘긴다
const diff = computed(() => {
  const a = byNo.value[fromNo.value];
  const b = byNo.value[toNo.value];
  if (!a || !b || a === b || a.body_md === b.body_md) return "";
  const patch = createTwoFilesPatch(
    `버전 ${a.version_no}`,
    `버전 ${b.version_no}`,
    withNewline(a.body_md),
    withNewline(b.body_md)
  );
  return diffHtml(patch, {
    outputFormat: narrow.value ? "line-by-line" : "side-by-side",
    matching: "lines",
    drawFileList: false,
    // 긴 한국어 문단이 가로로 잘리지 않게 줄바꿈한다 (좌우 행 높이도 한 표에서 맞춰진다)
    wrapLines: true,
  });
});

async function rollback(v) {
  rollingBack.value = v.version_no;
  error.value = "";
  notice.value = "";
  try {
    const res = await api(`/wiki/pages/${page.value.id}/rollback/`, {
      method: "POST",
      body: { version_no: v.version_no },
    });
    notice.value = `버전 ${v.version_no}의 내용으로 되돌렸습니다 (새 버전 ${res.current_version_no}).`;
    await loadVersions(page.value.id);
    pages.load().catch(() => {});
  } catch (e) {
    error.value =
      e instanceof ApiError && e.status === 404 ? "해당 버전이 없습니다." : errorText(e);
  } finally {
    rollingBack.value = null;
  }
}
</script>

<template>
  <AppShell>
    <template #crumbs>
      <Library :size="16" aria-hidden="true" />
      <RouterLink to="/wiki">라이브러리</RouterLink>
      <ChevronRight :size="14" aria-hidden="true" />
      <RouterLink v-if="page" :to="`/wiki/${page.slug}`">{{ page.title }}</RouterLink>
      <ChevronRight v-if="page" :size="14" aria-hidden="true" />
      <strong>버전 기록</strong>
    </template>
    <template #actions>
      <RouterLink v-if="page" :to="`/wiki/${page.slug}`" class="subtle back">
        <ArrowLeft :size="15" aria-hidden="true" />
        문서로 돌아가기
      </RouterLink>
    </template>

    <main class="history">
      <header class="history-head">
        <h1>{{ page?.title || "버전 기록" }}</h1>
        <p>버전마다 무엇이 바뀌었고 어떤 원문이 새 근거가 됐는지 보여 줍니다.</p>
      </header>

      <div role="status" aria-live="polite">
        <p v-if="notice" class="notice">{{ notice }}</p>
      </div>
      <p v-if="error" class="save-error" role="alert">{{ error }}</p>

      <p v-if="pages.loaded && !page" class="empty">문서를 찾을 수 없습니다.</p>
      <p v-else-if="!versions.length && (loading || !pages.loaded)" class="empty">불러오는 중…</p>

      <div v-if="versions.length" class="history-grid">
        <section class="timeline" aria-labelledby="timeline-title">
          <h2 id="timeline-title">변경 이력</h2>
          <ol>
            <li
              v-for="v in versions"
              :key="v.id"
              :aria-current="v.version_no === currentNo ? 'true' : undefined"
            >
              <div class="version-line">
                <strong>버전 {{ v.version_no }}</strong>
                <span class="author" :data-author="v.author_type">{{ authorOf(v) }}</span>
                <span v-if="v.version_no === currentNo" class="current">현재</span>
              </div>
              <time :datetime="v.created_at">{{ formatDateTime(v.created_at) }}</time>
              <p v-if="v.change_summary" class="change">{{ v.change_summary }}</p>
              <ul v-if="v.sources.length" class="sources" aria-label="이 버전에서 새로 인용한 원문">
                <li v-for="s in v.sources" :key="`${s.document_id}-${s.collected_at}`">
                  <a
                    v-if="httpUrl(s.original_url)"
                    :href="httpUrl(s.original_url)"
                    target="_blank"
                    rel="noopener noreferrer"
                    >{{ s.title }}</a
                  >
                  <span v-else>{{ s.title }}</span>
                  <small>{{ formatDate(s.collected_at) }} 수집</small>
                </li>
              </ul>
              <p v-else class="no-sources">이 버전에서 새로 인용한 원문 없음</p>
              <button
                v-if="v.version_no !== currentNo"
                type="button"
                class="subtle rollback"
                :disabled="rollingBack !== null"
                @click="rollback(v)"
              >
                {{
                  rollingBack === v.version_no
                    ? "되돌리는 중…"
                    : `버전 ${v.version_no}${ro(v.version_no)} 되돌리기`
                }}
              </button>
            </li>
          </ol>
        </section>

        <section class="compare" aria-labelledby="compare-title">
          <h2 id="compare-title">버전 비교</h2>
          <p v-if="versions.length < 2" class="empty">아직 비교할 이전 버전이 없습니다.</p>
          <template v-else>
            <div class="pickers">
              <label>
                이전
                <select v-model.number="fromNo">
                  <option v-for="v in versions" :key="v.id" :value="v.version_no">
                    버전 {{ v.version_no }} · {{ authorOf(v) }}
                  </option>
                </select>
              </label>
              <ArrowRight :size="15" aria-hidden="true" />
              <label>
                이후
                <select v-model.number="toNo">
                  <option v-for="v in versions" :key="v.id" :value="v.version_no">
                    버전 {{ v.version_no }} · {{ authorOf(v) }}
                  </option>
                </select>
              </label>
            </div>
            <p v-if="fromNo === toNo" class="empty">
              같은 버전을 골랐습니다. 다른 버전을 고르세요.
            </p>
            <p v-else-if="!diff" class="empty">두 버전의 본문이 같습니다.</p>
            <!-- diff2html이 본문을 이스케이프해 만든 HTML이다 -->
            <!-- eslint-disable-next-line vue/no-v-html -->
            <div v-else class="diff" v-html="diff" />
          </template>
        </section>
      </div>
    </main>
  </AppShell>
</template>

<style scoped>
.history {
  max-width: 1500px;
  margin: 0 auto;
  padding: clamp(24px, 2.6vw, 42px) clamp(20px, 3vw, 50px) 64px;
}
.history-head h1 {
  font-size: clamp(24px, 2.2vw, 32px);
  letter-spacing: -0.035em;
}
.history-head p {
  margin-top: 6px;
  color: var(--muted);
  font-size: 14px;
  word-break: keep-all;
}
.history-grid {
  display: grid;
  grid-template-columns: minmax(260px, 340px) minmax(0, 1fr);
  gap: clamp(20px, 2.4vw, 40px);
  margin-top: 26px;
  align-items: start;
}
.history-grid h2 {
  margin-bottom: 12px;
  font-size: 15px;
  letter-spacing: -0.02em;
}
.timeline ol {
  list-style: none;
  padding: 0;
  border-left: 2px solid var(--line);
}
.timeline li {
  position: relative;
  padding: 0 0 22px 18px;
}
.timeline ol > li::before {
  content: "";
  position: absolute;
  left: -6px;
  top: 7px;
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: var(--paper);
  border: 2px solid #9aa9c5;
}
.timeline ol > li[aria-current]::before {
  background: var(--blue);
  border-color: var(--blue);
}
.version-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 15px;
}
.author {
  padding: 1px 7px;
  border-radius: 4px;
  font-size: 12px;
  color: var(--text);
  background: var(--rail);
}
.author[data-author="user"],
.author[data-author="proposal_accept"] {
  color: var(--blue);
  background: var(--blue-wash);
}
.author[data-author="rollback"] {
  color: #7a5414;
  background: var(--note);
}
.current {
  color: var(--blue);
  font-size: 12px;
  font-weight: 650;
}
.timeline time {
  display: block;
  margin-top: 2px;
  color: var(--muted);
  font-size: 12px;
}
.change {
  margin-top: 6px;
  font-size: 14px;
  line-height: 1.65;
  word-break: keep-all;
  overflow-wrap: anywhere;
}
.sources {
  list-style: none;
  margin-top: 8px;
  padding: 8px 10px;
  background: var(--note);
  border-radius: var(--round);
  font-size: 13px;
}
.sources li {
  padding: 0;
}
.sources li + li {
  margin-top: 4px;
}
.sources small {
  display: block;
  color: #645e50;
  font-size: 12px;
}
.no-sources {
  margin-top: 6px;
  color: var(--muted);
  font-size: 12px;
}
.rollback {
  margin-top: 8px;
  padding: 6px 10px;
  color: var(--blue);
  border: 1px solid var(--line);
}
.rollback:disabled {
  opacity: 0.55;
  cursor: progress;
}
.pickers {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 14px;
  font-size: 13px;
  color: var(--muted);
}
.pickers select {
  margin-left: 6px;
  padding: 6px 8px;
  font: inherit;
  color: var(--ink);
  background: #fff;
  border: 1px solid var(--line);
  border-radius: 6px;
}
.pickers select:focus-visible {
  outline: 2px solid var(--blue);
  outline-offset: 1px;
}
.back {
  display: flex;
  align-items: center;
  gap: 6px;
  text-decoration: none;
  color: var(--blue);
}
.breadcrumbs a {
  color: inherit;
  text-decoration: none;
}
.breadcrumbs a:hover {
  color: var(--blue);
}
/* diff2html 마크업은 v-html이라 :deep으로만 닿는다. 파일 머리(이름·Viewed 체크박스)는 숨긴다 */
.diff :deep(.d2h-file-header) {
  display: none;
}
.diff :deep(.d2h-file-wrapper) {
  margin: 0;
  border-color: var(--line);
  border-radius: var(--round);
}
.diff :deep(.d2h-diff-table) {
  font-family: inherit;
  font-size: 14px;
  line-height: 1.7;
}
@media (max-width: 1150px) {
  .history-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
