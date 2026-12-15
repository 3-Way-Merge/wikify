<script setup>
// S05 제안 검수: Dreaming 문장 패치(3단 비교)와 Compaction 문서 재구성(Diff 비교)을 검수한다.
import { computed, onBeforeUnmount, onMounted, reactive, ref } from "vue";
import { createTwoFilesPatch } from "diff";
import { html as diffHtml } from "diff2html";
import "diff2html/bundles/css/diff2html.min.css";
import { ListChecks } from "lucide-vue-next";
import { api, apiAll, ApiError, errorText } from "@/api/client";
import { formatDate } from "@/lib/format";
import { usePagesStore } from "@/stores/pages";
import AppShell from "@/components/AppShell.vue";

const REASONS = {
  conflict: "기존 내용과 충돌",
  user_edited: "직접 편집한 문서",
  delete: "삭제 제안",
  compaction: "문서 다듬기(Compaction)",
};
const OPS = {
  replace: "문장 교체",
  delete: "문장 삭제",
  add: "문장 추가",
  compact: "문서 전체 재구성",
};

const narrowQuery = window.matchMedia("(max-width: 900px)");
const narrow = ref(narrowQuery.matches);
const onNarrow = (e) => (narrow.value = e.matches);
narrowQuery.addEventListener("change", onNarrow);
onBeforeUnmount(() => narrowQuery.removeEventListener("change", onNarrow));

const withNewline = (text) => (text.endsWith("\n") ? text : `${text}\n`);
// diff2html은 줄 내용을 이스케이프하고 파일 이름도 고정 문구만 넘긴다
const compactDiff = (p) => {
  const before = p.candidate_json.before_body_md ?? p.candidate_json.before_text ?? "";
  const after = p.candidate_json.after_body_md ?? p.candidate_json.after_text ?? "";
  const patch = createTwoFilesPatch(
    "현재 문서",
    "재구성안",
    withNewline(before),
    withNewline(after)
  );
  return diffHtml(patch, {
    outputFormat: narrow.value ? "line-by-line" : "side-by-side",
    matching: "lines",
    drawFileList: false,
    wrapLines: true,
  });
};

const pages = usePagesStore();
const proposals = ref([]);
const loading = ref(true);
const loadError = ref("");
const notice = ref(null);
const busyId = ref(null);
const cardErrors = reactive({});
// source_chunk_id → GET /chunks/{id}/ 응답. 요청 중이거나 실패하면 null
const chunks = reactive({});

// [[slug|제목]]은 제목만 남기고 [n] 출처 마커는 지운다. 결과는 {{ }}로만 넣어 이스케이프된다
const plain = (text) =>
  (text || "")
    .replace(/\[\[(?:[^\]|]*\|)?([^\]]*)\]\]/g, "$1")
    .replace(/\s*\[\d+\]/g, "")
    .trim();
const httpUrl = (url) => (/^https?:\/\//i.test(url || "") ? url : null);
const opOf = (p) => p.candidate_json.op || "replace";

const pageById = computed(() => Object.fromEntries(pages.pages.map((p) => [p.id, p])));
// 서버 순서(기준 버전이 최근인 순)를 지키며 문서별로 묶는다
const groups = computed(() => {
  const byPage = new Map();
  for (const p of proposals.value) {
    if (!byPage.has(p.wiki_page_id)) {
      const page = pageById.value[p.wiki_page_id];
      byPage.set(p.wiki_page_id, {
        id: p.wiki_page_id,
        title: page?.title || p.wiki_page_title,
        slug: page?.slug,
        items: [],
      });
    }
    byPage.get(p.wiki_page_id).items.push(p);
  }
  return [...byPage.values()];
});

async function load() {
  try {
    proposals.value = await apiAll("/proposals/");
    loadError.value = "";
    loadSources();
  } catch (e) {
    loadError.value = errorText(e);
  } finally {
    loading.value = false;
  }
}

// 근거 원문의 제목·수집일. 청크 API가 실패해도 인용문은 그대로 보인다
function loadSources() {
  for (const p of proposals.value) {
    for (const { source_chunk_id: id } of p.candidate_json.citations || []) {
      if (id in chunks) continue;
      chunks[id] = null;
      api(`/chunks/${id}/`).then(
        (chunk) => (chunks[id] = chunk),
        () => {}
      );
    }
  }
}

async function decide(p, decision) {
  const group = groups.value.find((g) => g.id === p.wiki_page_id);
  busyId.value = p.id;
  notice.value = null;
  delete cardErrors[p.id];
  try {
    const res = await api(`/proposals/${p.id}/decision/`, { method: "POST", body: { decision } });
    proposals.value = proposals.value.filter((x) => x.id !== p.id);
    notice.value =
      decision === "accept"
        ? {
            text: `‘${group.title}’ 제안을 수락했습니다 (새 버전 ${res.new_version_no}).`,
            slug: group.slug,
          }
        : { text: `‘${group.title}’ 제안을 거절했습니다.` };
  } catch (e) {
    cardErrors[p.id] = errorText(e);
    // 409: 대상 문장이 그사이 바뀌었거나(VERSION_CONFLICT) 이미 처리된 제안. 목록을 다시 읽는다
    if (e instanceof ApiError && e.status === 409) {
      await load();
      if (!proposals.value.some((x) => x.id === p.id)) notice.value = { text: cardErrors[p.id] };
    }
  } finally {
    busyId.value = null;
    pages.load().catch(() => {});
  }
}

onMounted(() => {
  load();
  pages.load().catch(() => {});
});
</script>

<template>
  <AppShell>
    <template #crumbs>
      <ListChecks :size="16" aria-hidden="true" />
      <strong>제안 검수</strong>
    </template>

    <main class="review">
      <header class="review-head">
        <h1>제안 검수</h1>
        <p>
          Dreaming이 바로 반영하지 않고 확인을 요청한 변경입니다. 근거 원문을 보고 수락하거나
          거절하세요.
        </p>
      </header>

      <div role="status" aria-live="polite">
        <p v-if="notice" class="notice">
          {{ notice.text }}
          <RouterLink v-if="notice.slug" :to="`/wiki/${notice.slug}/history`">
            버전 기록 보기
          </RouterLink>
        </p>
      </div>

      <p v-if="loading" class="empty">불러오는 중…</p>
      <p v-else-if="loadError" class="save-error" role="alert">{{ loadError }}</p>
      <p v-else-if="!proposals.length" class="empty">승인 대기 중인 제안이 없습니다</p>

      <section v-for="g in groups" :key="g.id" class="page-group" :aria-labelledby="`page-${g.id}`">
        <h2 :id="`page-${g.id}`">
          <RouterLink v-if="g.slug" :to="`/wiki/${g.slug}`">{{ g.title }}</RouterLink>
          <template v-else>{{ g.title }}</template>
          <small>{{ g.items.length }}건</small>
        </h2>

        <article v-for="p in g.items" :key="p.id" class="proposal" :aria-busy="busyId === p.id">
          <header class="proposal-head">
            <span class="reason" :data-reason="p.reason">{{ REASONS[p.reason] || p.reason }}</span>
            <span class="op">{{ OPS[opOf(p)] || opOf(p) }}</span>
          </header>
          <p v-if="p.candidate_json.change_summary" class="summary">
            {{ p.candidate_json.change_summary }}
          </p>

          <div v-if="opOf(p) === 'compact'" class="compact-review">
            <!-- eslint-disable-next-line vue/no-v-html -- diff2html escapes diff line content -->
            <div class="compact-diff" v-html="compactDiff(p)"></div>
            <div class="column evidence compact-evidence">
              <h3>연결된 근거 원문 ({{ (p.candidate_json.citations || []).length }}건)</h3>
              <figure v-for="(c, i) in p.candidate_json.citations" :key="i">
                <blockquote class="excerpt">{{ plain(c.quote_text) }}</blockquote>
                <figcaption v-if="chunks[c.source_chunk_id]">
                  <a
                    v-if="httpUrl(chunks[c.source_chunk_id].document.original_url)"
                    :href="httpUrl(chunks[c.source_chunk_id].document.original_url)"
                    target="_blank"
                    rel="noopener noreferrer"
                    >{{ chunks[c.source_chunk_id].document.title }}</a
                  >
                  <span v-else>{{ chunks[c.source_chunk_id].document.title }}</span>
                  ·
                  {{
                    formatDate(
                      chunks[c.source_chunk_id].version_collected_at ||
                        chunks[c.source_chunk_id].document.collected_at
                    )
                  }}
                  수집
                </figcaption>
              </figure>
              <p v-if="!p.candidate_json.citations?.length" class="none">인용한 원문이 없습니다</p>
            </div>
          </div>

          <div v-else class="compare">
            <div class="column before">
              <h3>기존 문장</h3>
              <p v-if="p.candidate_json.before_text" :class="{ removed: opOf(p) === 'delete' }">
                {{ plain(p.candidate_json.before_text) }}
              </p>
              <p v-else class="none">새로 추가하는 문장입니다</p>
            </div>
            <div class="column after">
              <h3>변경안</h3>
              <p v-if="opOf(p) === 'delete'" class="none">삭제</p>
              <p v-else>{{ plain(p.candidate_json.after_text) }}</p>
            </div>
            <div class="column evidence">
              <h3>근거 원문</h3>
              <figure v-for="(c, i) in p.candidate_json.citations" :key="i">
                <blockquote class="excerpt">{{ plain(c.quote_text) }}</blockquote>
                <figcaption v-if="chunks[c.source_chunk_id]">
                  <a
                    v-if="httpUrl(chunks[c.source_chunk_id].document.original_url)"
                    :href="httpUrl(chunks[c.source_chunk_id].document.original_url)"
                    target="_blank"
                    rel="noopener noreferrer"
                    >{{ chunks[c.source_chunk_id].document.title }}</a
                  >
                  <span v-else>{{ chunks[c.source_chunk_id].document.title }}</span>
                  ·
                  {{
                    formatDate(
                      chunks[c.source_chunk_id].version_collected_at ||
                        chunks[c.source_chunk_id].document.collected_at
                    )
                  }}
                  수집
                </figcaption>
              </figure>
              <p v-if="!p.candidate_json.citations?.length" class="none">인용한 원문이 없습니다</p>
            </div>
          </div>

          <p v-if="cardErrors[p.id]" class="save-error" role="alert">{{ cardErrors[p.id] }}</p>
          <footer class="decide">
            <button
              type="button"
              class="subtle reject"
              :disabled="busyId !== null"
              @click="decide(p, 'reject')"
            >
              거절
            </button>
            <button
              type="button"
              class="primary"
              :disabled="busyId !== null"
              @click="decide(p, 'accept')"
            >
              수락
            </button>
          </footer>
        </article>
      </section>
    </main>
  </AppShell>
</template>

<style scoped>
.review {
  max-width: 1240px;
  margin: 0 auto;
  padding: clamp(24px, 2.6vw, 42px) clamp(20px, 3vw, 50px) 64px;
}
.review-head h1 {
  font-size: clamp(24px, 2.2vw, 32px);
  letter-spacing: -0.035em;
}
.review-head p {
  margin-top: 6px;
  color: var(--muted);
  font-size: 14px;
  word-break: keep-all;
}
.page-group {
  margin-top: 30px;
}
.page-group h2 {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--line);
  font-size: 19px;
  letter-spacing: -0.03em;
}
.page-group h2 small {
  color: var(--muted);
  font-size: 13px;
  font-weight: 500;
}
.proposal {
  margin-top: 16px;
  padding: 18px 20px;
  background: #fff;
  border: 1px solid var(--line);
  border-radius: 10px;
}
.proposal-head {
  display: flex;
  align-items: center;
  gap: 10px;
}
.reason {
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 12px;
  font-weight: 650;
  color: #7a5414;
  background: var(--note);
}
.reason[data-reason="user_edited"] {
  color: var(--blue);
  background: var(--blue-wash);
}
.reason[data-reason="delete"] {
  color: #883a1c;
  background: #faeee8;
}
.reason[data-reason="compaction"] {
  color: #1f5c43;
  background: #e6f4ee;
}
.compact-review {
  display: grid;
  gap: 12px;
  margin-top: 14px;
}
.compact-diff {
  overflow-x: auto;
  border: 1px solid var(--line);
  border-radius: var(--round);
}
.compact-evidence {
  max-height: 240px;
  overflow-y: auto;
}
.op {
  color: var(--muted);
  font-size: 12px;
}
.summary {
  margin-top: 8px;
  color: var(--text);
  font-size: 14px;
  word-break: keep-all;
}
.compare {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin-top: 14px;
}
.column {
  padding: 14px 16px;
  border-radius: var(--round);
  background: var(--rail);
  font-size: 15px;
  line-height: 1.75;
  word-break: keep-all;
  overflow-wrap: anywhere;
}
.column.after {
  background: var(--blue-wash);
}
.column.evidence {
  background: var(--note);
}
.column h3 {
  margin-bottom: 6px;
  color: var(--muted);
  font-size: 12px;
  font-weight: 700;
}
.column.after h3 {
  color: var(--blue);
}
.column.evidence h3 {
  color: #6c5525;
}
.removed {
  text-decoration: line-through;
  text-decoration-color: #b0583a;
}
.none {
  color: var(--muted);
  font-size: 14px;
}
.evidence figure {
  margin: 0;
}
.evidence figure + figure {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid #e6dcc0;
}
.evidence blockquote {
  margin: 0;
}
.evidence figcaption {
  margin-top: 4px;
  color: #645e50;
  font-size: 12px;
}
.decide {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 14px;
}
.reject {
  border: 1px solid var(--line);
}
.decide button:disabled {
  opacity: 0.55;
  cursor: progress;
}
@media (max-width: 900px) {
  .compare {
    grid-template-columns: minmax(0, 1fr);
  }
  .proposal {
    padding: 16px;
  }
}
</style>
