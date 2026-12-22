<script setup>
// S06 버전 Diff·롤백 + S09 이슈 타임라인. Diff는 서버가 아니라 화면에서 두 body_md로 만든다.
import { computed, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { createTwoFilesPatch } from "diff";
import { html as diffHtml } from "diff2html";
import "diff2html/bundles/css/diff2html.min.css";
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
// 숨긴 문서(현재 본문이 빈 문서)는 목록에 없다. 고아 정리 대화상자가 넘긴 page_id로 상세를 읽는다
const hidden = ref(null);
const lookingUp = ref(false);
const page = computed(() => pages.bySlug[route.params.slug] || hidden.value);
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

watch(
  () => [pages.loaded, route.params.slug, route.query.page_id],
  async ([loaded, slug, pageId]) => {
    if (hidden.value?.slug !== slug) hidden.value = null;
    if (!loaded || pages.bySlug[slug] || hidden.value || typeof pageId !== "string") return;
    lookingUp.value = true;
    try {
      const detail = await api(`/wiki/pages/${pageId}/`);
      if (detail.slug === slug) hidden.value = detail;
    } catch {
      // 없는 문서는 아래 "문서를 찾을 수 없습니다"로 보인다
    } finally {
      lookingUp.value = false;
    }
  },
  { immediate: true }
);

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
    // 720px 본문 열 안에서 읽으므로 늘 한 열(위아래)로 비교한다
    outputFormat: "line-by-line",
    matching: "lines",
    drawFileList: false,
    // 긴 한국어 문단이 가로로 잘리지 않게 줄바꿈한다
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
      <RouterLink to="/wiki">위키</RouterLink>
      <template v-if="page">
        <span class="sep" aria-hidden="true">/</span>
        <RouterLink :to="`/wiki/${page.slug}`">{{ page.title }}</RouterLink>
      </template>
      <span class="sep" aria-hidden="true">/</span>
      <strong>버전 기록</strong>
    </template>

    <main class="page">
      <div class="doc">
        <h1 class="doc-title minor">{{ page?.title || "버전 기록" }}</h1>

        <div role="status" aria-live="polite">
          <p v-if="notice" class="notice">{{ notice }}</p>
        </div>
        <p v-if="error" class="save-error" role="alert">{{ error }}</p>

        <p v-if="pages.loaded && !page && !lookingUp" class="empty">문서를 찾을 수 없습니다.</p>
        <template v-else-if="!versions.length && (loading || lookingUp || !pages.loaded)">
          <p class="sr-only" role="status">버전 기록을 불러오는 중입니다.</p>
          <ol class="versions skeleton" aria-hidden="true">
            <li v-for="w in [56, 72, 40]" :key="w">
              <i style="width: 48px"></i>
              <div class="what">
                <p><i :style="{ width: `${w}%` }"></i></p>
                <p class="meta"><i style="width: 120px"></i></p>
              </div>
            </li>
          </ol>
        </template>

        <template v-if="versions.length">
          <section aria-labelledby="timeline-title">
            <h2 id="timeline-title" class="sr-only">변경 이력</h2>
            <ol class="versions">
              <li
                v-for="v in versions"
                :key="v.id"
                :aria-current="v.version_no === currentNo ? 'true' : undefined"
              >
                <strong>버전 {{ v.version_no }}</strong>
                <div class="what">
                  <p v-if="v.change_summary">{{ v.change_summary }}</p>
                  <p class="meta">
                    <time :datetime="v.created_at">{{ formatDateTime(v.created_at) }}</time>
                    <span>{{ authorOf(v) }}</span>
                  </p>
                  <ul v-if="v.sources.length" aria-label="이 버전에서 새로 인용한 원문">
                    <li
                      v-for="s in v.sources"
                      :key="`${s.document_id}-${s.collected_at}`"
                      class="meta"
                    >
                      <a
                        v-if="httpUrl(s.original_url)"
                        class="link"
                        :href="httpUrl(s.original_url)"
                        target="_blank"
                        rel="noopener noreferrer"
                        >{{ s.title }}</a
                      >
                      <span v-else>{{ s.title }}</span>
                      <small>{{ formatDate(s.collected_at) }} 수집</small>
                    </li>
                  </ul>
                  <p v-else class="meta">이 버전에서 새로 인용한 원문 없음</p>
                </div>
                <span v-if="v.version_no === currentNo" class="current">현재</span>
                <!-- 줄 머리가 이미 버전 번호라 글자는 짧게 두고, 읽어 주는 이름은 예전 문구 그대로 둔다 -->
                <button
                  v-if="v.version_no !== currentNo"
                  type="button"
                  class="btn"
                  :disabled="rollingBack !== null"
                  :aria-label="
                    rollingBack === v.version_no
                      ? '되돌리는 중…'
                      : `버전 ${v.version_no}${ro(v.version_no)} 되돌리기`
                  "
                  @click="rollback(v)"
                >
                  {{ rollingBack === v.version_no ? "되돌리는 중…" : "되돌리기" }}
                </button>
              </li>
            </ol>
          </section>

          <section class="compare" aria-labelledby="compare-title">
            <div class="form bare pickers">
              <h2 id="compare-title">버전 비교</h2>
              <template v-if="versions.length > 1">
                <label>
                  이전
                  <select v-model.number="fromNo">
                    <option v-for="v in versions" :key="v.id" :value="v.version_no">
                      버전 {{ v.version_no }} ({{ authorOf(v) }})
                    </option>
                  </select>
                </label>
                <label>
                  이후
                  <select v-model.number="toNo">
                    <option v-for="v in versions" :key="v.id" :value="v.version_no">
                      버전 {{ v.version_no }} ({{ authorOf(v) }})
                    </option>
                  </select>
                </label>
              </template>
            </div>
            <p v-if="versions.length < 2" class="empty">아직 비교할 이전 버전이 없습니다.</p>
            <template v-else>
              <p v-if="fromNo === toNo" class="empty">
                같은 버전을 골랐습니다. 다른 버전을 고르세요.
              </p>
              <p v-else-if="!diff" class="empty">두 버전의 본문이 같습니다.</p>
              <!-- diff2html이 본문을 이스케이프해 만든 HTML이다 -->
              <!-- eslint-disable-next-line vue/no-v-html -->
              <div v-else class="diff" v-html="diff" />
            </template>
          </section>
        </template>
      </div>
    </main>
  </AppShell>
</template>

<style scoped>
/* 전역 .doc > .notice 여백은 role="status" 감싸개 안쪽까지 닿지 않는다 */
.notice,
.doc > .empty {
  margin-top: 16px;
}
ol,
ul {
  padding: 0;
  list-style: none;
}
.versions {
  margin-top: 24px;
  font-variant-numeric: tabular-nums;
}
/* 줄 머리(버전 번호), 내용, 줄 끝(현재 표시 또는 되돌리기) */
.versions > li {
  display: grid;
  grid-template-columns: 64px minmax(0, 1fr) auto;
  align-items: start;
  column-gap: 16px;
  padding: 12px 0;
  border-bottom: 1px solid var(--hairline);
}
.versions strong {
  font-weight: 500;
}
/* 띄어쓰기 없는 긴 제목(파일 이름 등)도 열 안에서 줄바꿈되게 한다 */
.what,
.what ul {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 4px;
  word-break: keep-all;
  overflow-wrap: anywhere;
}
.meta {
  display: flex;
  flex-wrap: wrap;
  gap: 0 12px;
  color: var(--ink-2);
  font-size: 12px;
  line-height: 16px;
}
.meta small {
  font-size: inherit;
}
/* 28px 버튼을 20px 첫 줄 가운데에 맞춘다. "현재"는 버튼 글자와 같은 자리에 놓인다 */
.versions .btn {
  margin: -4px 0;
}
.current {
  padding: 0 8px;
  color: var(--ink-2);
}
.compare {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 16px;
  margin-top: 48px;
}
.compare h2 {
  margin-right: auto;
  font-size: 16px;
  font-weight: 600;
  line-height: 24px;
}
.pickers {
  display: flex;
  align-items: center;
  gap: 8px;
}
</style>
