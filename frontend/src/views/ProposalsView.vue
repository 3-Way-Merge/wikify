<script setup>
// S05 제안 검수: Dreaming 문장 패치와 Compaction 문서 재구성을 한 건씩 문서처럼 읽고 수락·거절한다.
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { createTwoFilesPatch, diffWords } from "diff";
import { html as diffHtml } from "diff2html";
import "diff2html/bundles/css/diff2html.min.css";
import { ChevronDown, ChevronUp } from "lucide-vue-next";
import { api, apiAll, ApiError, errorText } from "@/api/client";
import { formatDate } from "@/lib/format";
import { usePagesStore } from "@/stores/pages";
import AppShell from "@/components/AppShell.vue";

const REASONS = {
  conflict: "충돌",
  user_edited: "직접 편집 보호",
  delete: "삭제 제안",
  compaction: "문서 다듬기",
};
// 왜 자동으로 반영하지 않고 확인을 요청했는지 (AGENTS.md §6.4)
const WHY = {
  conflict: "새 원문이 기존 문장과 달라 자동으로 바꾸지 않았습니다.",
  user_edited: "직접 고친 문장이라 자동으로 바꾸지 않았습니다.",
  delete: "문장을 지우는 변경이라 자동으로 반영하지 않았습니다.",
  compaction: "문서 전체를 다시 구성한 결과라 자동으로 반영하지 않았습니다.",
};
// 근거가 모두 사라진 문서의 재구성 제안은 본문이 비어 있다. 수락하면 숨는다
const EMPTIED =
  "이 문서가 인용한 문단이 원문에서 모두 사라졌습니다. 수락하면 문서를 비우고 목록과 검색에서 숨깁니다. 원문을 잘못 읽은 것 같으면 거절하세요.";
const emptied = (p) => p.reason === "compaction" && p.candidate_json.after_body_md === "";
const OPS = {
  replace: "문장 교체",
  delete: "문장 삭제",
  add: "문장 추가",
  compact: "문서 전체 재구성",
};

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
    outputFormat: "line-by-line",
    matching: "lines",
    drawFileList: false,
    wrapLines: true,
    // 다시 쓴 문단은 거의 모든 낱말이 달라 줄 안 강조가 얼룩만 만든다. 줄 단위 틴트만 남긴다
    maxLineLengthHighlight: 0,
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

// [[slug|제목]]은 제목만 남기고 [^n] 출처 마커는 지운다. 결과는 {{ }}로만 넣어 이스케이프된다
const plain = (text) =>
  (text || "")
    .replace(/\[\[(?:[^\]|]*\|)?([^\]]*)\]\]/g, "$1")
    .replace(/\s*\[\^\d+\]/g, "")
    .trim();
const httpUrl = (url) => (/^https?:\/\//i.test(url || "") ? url : null);
const opOf = (p) => p.candidate_json.op || "replace";
// 기존 문장과 변경안에서 달라진 낱말 [{value, added?, removed?}]. 화면에는 {{ }}로만 넣는다.
// 한글은 기본 토크나이저가 음절마다 끊으므로 어절 단위로 나눈다
const korean = new Intl.Segmenter("ko", { granularity: "word" });
const wordDiff = (p) =>
  diffWords(plain(p.candidate_json.before_text), plain(p.candidate_json.after_text), {
    intlSegmenter: korean,
  });

// Compaction이 제목을 바꾸자고 할 때만 낱말 Diff를 돌려준다. 예전 제안에는 제목 필드가 없다
const titleDiff = (p) => {
  const { before_title: before, after_title: after } = p.candidate_json;
  return before && after && before !== after
    ? diffWords(before, after, { intlSegmenter: korean })
    : null;
};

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

// 지금 읽는 제안은 목록에서의 자리로 기억한다. 처리된 제안이 빠지면 그 자리의 다음 제안이 열린다
const ordered = computed(() => groups.value.flatMap((g) => g.items));
const cursor = ref(0);
const at = computed(() => Math.min(cursor.value, ordered.value.length - 1));
const active = computed(() => ordered.value[at.value]);
const activeGroup = computed(() => groups.value.find((g) => g.id === active.value?.wiki_page_id));
// 다른 제안이 열리면 본문을 맨 위부터 보여 준다
const scroller = ref(null);
watch(
  () => active.value?.id,
  () => scroller.value?.scrollTo(0, 0)
);

async function load() {
  try {
    const fetched = await apiAll("/proposals/");
    // 새 제안이 앞에 끼어도 읽던 제안을 그대로 둔다
    const reading = active.value?.id;
    proposals.value = fetched;
    const moved = ordered.value.findIndex((p) => p.id === reading);
    if (moved >= 0) cursor.value = moved;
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
            pageId: group.id,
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
  window.addEventListener("wikify:dreaming-finished", load);
  window.addEventListener("wikify:compaction-finished", load);
});
onBeforeUnmount(() => {
  window.removeEventListener("wikify:dreaming-finished", load);
  window.removeEventListener("wikify:compaction-finished", load);
});
</script>

<template>
  <AppShell>
    <template #rail>
      <nav v-if="ordered.length" class="queue" aria-label="승인 대기 제안">
        <template v-for="g in groups" :key="g.id">
          <div class="side-label">
            <h2>{{ g.title }}</h2>
          </div>
          <button
            v-for="p in g.items"
            :key="p.id"
            type="button"
            class="nav-row"
            :data-reason="p.reason"
            :aria-current="p === active ? 'true' : undefined"
            :disabled="busyId !== null"
            @click="cursor = ordered.indexOf(p)"
          >
            <span>{{ REASONS[p.reason] || p.reason }}</span>
            <small class="count">{{ OPS[opOf(p)] || opOf(p) }}</small>
          </button>
        </template>
      </nav>
      <div v-else-if="loading" class="queue skeleton" aria-hidden="true">
        <div class="side-label"><i style="width: 40%"></i></div>
        <div v-for="w in [64, 48, 56]" :key="w" class="nav-row">
          <i :style="{ width: `${w}%` }"></i>
        </div>
      </div>
    </template>
    <template #crumbs>
      <template v-if="active">
        <span>제안 검수</span>
        <span class="sep" aria-hidden="true">/</span>
        <strong>{{ activeGroup.title }}</strong>
      </template>
      <strong v-else>제안 검수</strong>
    </template>
    <template v-if="active" #actions>
      <span class="step">{{ at + 1 }} / {{ ordered.length }}</span>
      <button
        type="button"
        class="btn btn-icon"
        aria-label="이전 제안"
        :disabled="busyId !== null || at <= 0"
        @click="cursor = at - 1"
      >
        <ChevronUp :size="16" />
      </button>
      <button
        type="button"
        class="btn btn-icon"
        aria-label="다음 제안"
        :disabled="busyId !== null || at >= ordered.length - 1"
        @click="cursor = at + 1"
      >
        <ChevronDown :size="16" />
      </button>
      <span class="bar-sep" aria-hidden="true"></span>
      <!-- 제안마다 버튼을 새로 그려, 앞 제안에 한 입력(Enter 반복·더블클릭)이 다음 제안에 이어지지 않게 한다 -->
      <button
        :key="`reject-${active.id}`"
        type="button"
        class="btn"
        data-action="reject"
        :disabled="busyId !== null"
        @click="decide(active, 'reject')"
      >
        거절
      </button>
      <button
        :key="`accept-${active.id}`"
        type="button"
        class="btn btn-primary"
        data-action="accept"
        :disabled="busyId !== null"
        @click="decide(active, 'accept')"
      >
        수락
      </button>
    </template>

    <main ref="scroller" class="page">
      <div class="doc">
        <div role="status" aria-live="polite">
          <p v-if="notice" class="notice outcome">
            {{ notice.text }}
            <RouterLink
              v-if="notice.slug"
              :to="`/wiki/${notice.slug}/history?page_id=${notice.pageId}`"
            >
              버전 기록 보기
            </RouterLink>
          </p>
        </div>

        <template v-if="loading">
          <p class="sr-only" role="status">제안을 불러오는 중입니다.</p>
          <div class="skeleton" aria-hidden="true">
            <div class="doc-title minor"><i style="width: 28%"></i></div>
            <p class="why"><i style="width: 72%"></i></p>
            <div class="change">
              <p><i></i><i style="width: 48%"></i></p>
              <p><i></i><i style="width: 60%"></i></p>
            </div>
          </div>
        </template>
        <p v-else-if="loadError" class="save-error" role="alert">{{ loadError }}</p>
        <div v-else-if="!active" class="empty">
          <b>승인 대기 중인 제안이 없습니다</b>
          <p>Dreaming이나 문서 다듬기가 확인을 요청한 변경이 여기에 모입니다.</p>
        </div>

        <article v-if="active" :key="active.id" :aria-busy="busyId === active.id">
          <h1 class="doc-title minor">
            <RouterLink v-if="activeGroup.slug" :to="`/wiki/${activeGroup.slug}`">
              {{ activeGroup.title }}
            </RouterLink>
            <template v-else>{{ activeGroup.title }}</template>
          </h1>
          <p v-if="cardErrors[active.id]" class="save-error" role="alert">
            {{ cardErrors[active.id] }}
          </p>
          <p class="why">
            <b :data-reason="active.reason">{{ REASONS[active.reason] || active.reason }}</b>
            {{ emptied(active) ? EMPTIED : WHY[active.reason] }}
          </p>
          <p v-if="active.candidate_json.change_summary" class="summary">
            {{ active.candidate_json.change_summary }}
          </p>

          <p v-if="opOf(active) === 'compact' && titleDiff(active)" class="title-change">
            <b>제목 변경</b>
            <span>
              <span class="sr-only">기존 제목</span>
              <template v-for="(part, i) in titleDiff(active)" :key="i">
                <del v-if="part.removed">{{ part.value }}</del>
                <template v-else-if="!part.added">{{ part.value }}</template>
              </template>
            </span>
            <span aria-hidden="true">→</span>
            <span>
              <span class="sr-only">새 제목</span>
              <template v-for="(part, i) in titleDiff(active)" :key="i">
                <ins v-if="part.added">{{ part.value }}</ins>
                <template v-else-if="!part.removed">{{ part.value }}</template>
              </template>
            </span>
          </p>
          <!-- eslint-disable-next-line vue/no-v-html -- diff2html escapes diff line content -->
          <div v-if="opOf(active) === 'compact'" class="diff" v-html="compactDiff(active)"></div>
          <!-- 문장 하나의 변경: 지우는 문장(−)과 넣는 문장(+)을 Diff와 같은 줄 모양으로 쌓는다 -->
          <div v-else class="change">
            <p v-if="active.candidate_json.before_text" class="was">
              <span class="sr-only">기존 문장</span>
              <template v-for="(part, i) in wordDiff(active)" :key="i">
                <del v-if="part.removed">{{ part.value }}</del>
                <template v-else-if="!part.added">{{ part.value }}</template>
              </template>
            </p>
            <p v-if="opOf(active) !== 'delete'" class="now">
              <span class="sr-only">변경안</span>
              <template v-for="(part, i) in wordDiff(active)" :key="i">
                <ins v-if="part.added">{{ part.value }}</ins>
                <template v-else-if="!part.removed">{{ part.value }}</template>
              </template>
            </p>
          </div>

          <section class="evidence" aria-labelledby="evidence-title">
            <h2 id="evidence-title">근거 원문</h2>
            <figure v-for="(c, i) in active.candidate_json.citations" :key="i">
              <blockquote>{{ plain(c.quote_text) }}</blockquote>
              <figcaption v-if="chunks[c.source_chunk_id]">
                <a
                  v-if="httpUrl(chunks[c.source_chunk_id].document.original_url)"
                  class="link"
                  :href="httpUrl(chunks[c.source_chunk_id].document.original_url)"
                  target="_blank"
                  rel="noopener noreferrer"
                  >{{ chunks[c.source_chunk_id].document.title }}</a
                >
                <span v-else>{{ chunks[c.source_chunk_id].document.title }}</span>
                <span>
                  {{
                    formatDate(
                      chunks[c.source_chunk_id].version_collected_at ||
                        chunks[c.source_chunk_id].document.collected_at
                    )
                  }}
                  수집
                </span>
              </figcaption>
            </figure>
            <p v-if="!active.candidate_json.citations?.length" class="none">
              인용한 원문이 없습니다
            </p>
          </section>
        </article>
      </div>
    </main>
  </AppShell>
</template>

<style scoped>
.queue {
  padding: 0 8px 16px;
}
/* 제안이 바뀐 직후에는 잠깐 눌리지 않게 해, 더블클릭의 둘째 클릭이 다음 제안을 처리하지 않게 한다.
   보이는 움직임이 아니라서 '동작 줄이기'의 전역 animation: none보다 앞서게 !important를 붙인다 */
[data-action] {
  animation: arm 400ms step-end !important;
}
@keyframes arm {
  from {
    pointer-events: none;
  }
}
.outcome {
  margin-bottom: 32px;
}
.doc > article > .save-error {
  margin-top: 16px;
}
/* 왜 확인을 요청했는지: 사유 이름과 한 줄 설명 */
.why {
  margin-top: 8px;
  word-break: keep-all;
  overflow-wrap: anywhere;
}
.why b {
  margin-right: 8px;
  font-weight: 600;
}
.summary {
  color: var(--ink-2);
  word-break: keep-all;
  overflow-wrap: anywhere;
}
.title-change {
  display: flex;
  flex-wrap: wrap;
  gap: 0 8px;
  margin-top: 32px;
  word-break: keep-all;
  overflow-wrap: anywhere;
}
.title-change b {
  font-weight: 600;
}
/* 전역 .diff와 같은 줄 모양: 틴트는 본문 열보다 24px씩 넓고, 그 여백에 −/+가 놓인다 */
.change,
.diff {
  margin-top: 32px;
}
.change {
  margin-inline: -24px;
  overflow: hidden;
  border-radius: var(--radius);
  font-size: 16px;
  line-height: 1.7;
  word-break: keep-all;
  overflow-wrap: anywhere;
}
.change p {
  position: relative;
  padding: 4px 24px;
}
.change p::before {
  position: absolute;
  left: 0;
  width: 24px;
  color: var(--ink-2);
  text-align: center;
}
.was {
  background: var(--danger-tint);
}
.was::before {
  content: "-";
}
.now {
  background: var(--added-tint);
}
.now::before {
  content: "+";
}
del,
ins {
  padding: 2px 0;
  border-radius: 2px;
  text-decoration: none;
  -webkit-box-decoration-break: clone;
  box-decoration-break: clone;
}
del {
  background: var(--del-mark);
}
ins {
  background: var(--ins-mark);
}
/* 문장을 통째로 넣거나 지우는 제안은 줄 틴트만으로 충분하다 */
.change p:only-child del,
.change p:only-child ins {
  background: none;
}
.none {
  color: var(--ink-2);
}
.evidence {
  margin-top: 48px;
}
.evidence h2 {
  color: var(--ink-2);
  font-size: 12px;
  font-weight: 500;
}
.evidence figure {
  padding: 12px 0;
}
.evidence figure + figure {
  border-top: 1px solid var(--hairline);
}
.evidence blockquote {
  line-height: 1.7;
  word-break: keep-all;
  overflow-wrap: anywhere;
}
.evidence figcaption {
  display: flex;
  flex-wrap: wrap;
  gap: 0 12px;
  margin-top: 4px;
  color: var(--ink-2);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.evidence .none {
  margin-top: 8px;
}
</style>
