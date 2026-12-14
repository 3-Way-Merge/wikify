<script setup>
// S02 원문 등록·목록·컴파일: 원문을 모으고, 고른 원문과 스키마로 위키를 만든 뒤 S03으로 보낸다.
import { computed, onMounted, onUnmounted, ref } from "vue";
import { RouterLink, useRouter } from "vue-router";
import { Files, Sparkles } from "lucide-vue-next";
import { ApiError, api, waitForJob } from "@/api/client";
import { formatDateTime } from "@/lib/format";
import { usePagesStore } from "@/stores/pages";
import AppShell from "@/components/AppShell.vue";
import SourceAddForm from "@/components/SourceAddForm.vue";
import SourceJobProgress from "@/components/SourceJobProgress.vue";

const router = useRouter();
const pages = usePagesStore();

const TYPE_LABEL = { notion: "Notion", url: "URL", pdf: "PDF", text: "텍스트", topic_auto: "토픽" };

const sources = ref([]);
const listState = ref("loading"); // loading | ok | error
// 이 화면에서 수집한 원문. 목록 API가 실패해도 컴파일할 수 있게 따로 둔다
const sessionRows = ref([]);
const selected = ref([]);
const fresh = ref([]);

const schemas = ref(null);
const schemaId = ref("");

const compileJob = ref(null);
const compiling = ref(false);
const compileError = ref("");
const compileNote = ref("");
const openPath = ref("");

// waitForJob은 멈출 수 없어서, 화면을 떠난 뒤 끝난 컴파일이 사용자를 끌고 가지 않게 막는다
let alive = true;
onUnmounted(() => {
  alive = false;
});

const rows = computed(() => {
  const listed = new Set(sources.value.map((s) => s.id));
  return [...sessionRows.value.filter((r) => !listed.has(r.id)), ...sources.value];
});
const schema = computed(() => schemas.value?.find((s) => s.id === schemaId.value));

const texts = (v) => (typeof v === "string" ? [v] : Object.values(v ?? {}).flatMap(texts));

function errorText(e) {
  if (!(e instanceof ApiError)) return "서버에 연결할 수 없습니다. 잠시 후 다시 시도하세요.";
  // DRF 검증 오류(없는 스키마, 청크 없는 원문)는 message가 영어 기본 문구라 detail의 사유를 보여 준다
  if (e.code === "INVALID") return texts(e.detail).join(" ") || e.message;
  return e.message;
}

async function loadSources() {
  try {
    // shortcut: 첫 페이지(50건)만 보인다. 원문이 50건을 넘으면 next를 따라간다
    sources.value = (await api("/sources/")).results;
    listState.value = "ok";
  } catch {
    listState.value = "error";
  }
}

async function loadSchemas() {
  try {
    schemas.value = (await api("/schemas/")).results;
    const preset = schemas.value.find((s) => s.name === "개념 위키") ?? schemas.value[0];
    schemaId.value = preset?.id ?? "";
  } catch {
    schemas.value = [];
  }
}

function onCollected(found) {
  const known = new Set(rows.value.map((r) => r.id));
  sessionRows.value = [...found.filter((r) => !known.has(r.id)), ...sessionRows.value];
  const ids = found.map((r) => r.id);
  selected.value = [...new Set([...selected.value, ...ids])];
  fresh.value = ids;
  loadSources();
}

async function compile() {
  compiling.value = true;
  compileJob.value = null;
  compileError.value = "";
  compileNote.value = "";
  openPath.value = "";
  try {
    const accepted = await api("/wiki/compile/", {
      method: "POST",
      body: { source_document_ids: selected.value, schema_id: schemaId.value },
    });
    // 같은 입력의 Job이 이미 돌고 있으면 서버가 그 job_id를 돌려주므로 그대로 따라간다
    compileJob.value = accepted;
    const done = await waitForJob(accepted.job_id, (j) => (compileJob.value = j));
    if (done.status === "failed") {
      const reason = done.error_message.replace(/^[A-Z_]+: /, "");
      compileError.value = `${reason} 기존 위키는 바뀌지 않았습니다.`;
      return;
    }
    await pages.load();
    if (!alive) return;
    const firstId = done.result_summary.wiki_page_ids[0];
    const page = pages.pages.find((p) => p.id === firstId) ?? pages.pages[0];
    const failed = done.result_summary.failed_pages;
    if (page && !failed.length) return router.push(`/wiki/${page.slug}`);
    openPath.value = page ? `/wiki/${page.slug}` : "";
    compileNote.value = failed.length
      ? `${failed.length}개 문서는 반영하지 않았습니다: ${failed.map((f) => `${f.slug}(${f.error_code})`).join(", ")}. 나머지 문서는 위키에 저장됐습니다.`
      : "바뀐 문서가 없습니다.";
  } catch (e) {
    compileError.value = errorText(e);
  } finally {
    compiling.value = false;
  }
}

onMounted(() => {
  loadSources();
  loadSchemas();
});
</script>

<template>
  <AppShell>
    <template #crumbs>
      <Files :size="16" aria-hidden="true" />
      <strong>원문</strong>
    </template>

    <main class="reader">
      <SourceAddForm class="panel" @collected="onCollected" />

      <section class="panel" aria-labelledby="list-title">
        <header class="side-title">
          <Files :size="20" aria-hidden="true" />
          <h2 id="list-title">원문 목록</h2>
          <span class="count">{{ rows.length }}건 · {{ selected.length }}건 선택됨</span>
        </header>
        <p v-if="listState === 'loading'" class="empty">불러오는 중…</p>
        <p v-else-if="listState === 'error'" class="save-error">
          원문 목록을 불러오지 못했습니다.
          <template v-if="sessionRows.length">아래는 이 화면에서 등록한 원문입니다.</template>
        </p>
        <p v-else-if="!rows.length" class="empty">
          아직 수집한 원문이 없습니다. Notion 페이지나 URL을 등록해 시작하세요.
        </p>
        <div v-if="rows.length" class="table-wrap">
          <table>
            <caption class="sr-only">
              위키를 만들 원문을 고르세요
            </caption>
            <thead>
              <tr>
                <th scope="col"><span class="sr-only">선택</span></th>
                <th scope="col">제목</th>
                <th scope="col">종류</th>
                <th scope="col">수집 시각</th>
                <th scope="col">버전</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in rows" :key="row.id" :class="{ fresh: fresh.includes(row.id) }">
                <td>
                  <input
                    :id="`source-${row.id}`"
                    v-model="selected"
                    type="checkbox"
                    :value="row.id"
                  />
                </td>
                <td>
                  <label :for="`source-${row.id}`">{{ row.title }}</label>
                </td>
                <td>
                  <span class="type">{{ TYPE_LABEL[row.source_type] ?? row.source_type }}</span>
                </td>
                <td class="num">{{ formatDateTime(row.collected_at) || "–" }}</td>
                <td class="num">
                  {{ row.latest_version_no ? `v${row.latest_version_no}` : "–" }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="panel" aria-labelledby="compile-title">
        <header class="side-title">
          <Sparkles :size="20" aria-hidden="true" />
          <h2 id="compile-title">위키 만들기</h2>
        </header>
        <p v-if="schemas && !schemas.length" class="save-error">
          사용할 스키마가 없습니다. 스키마 목록을 불러오지 못했거나 프리셋이 적재되지 않았습니다.
        </p>
        <label v-else class="schema">
          스키마
          <select v-model="schemaId" :disabled="compiling">
            <option v-for="s in schemas" :key="s.id" :value="s.id">
              {{ s.name }} · revision {{ s.revision }}
            </option>
          </select>
        </label>
        <p v-if="schema?.rules_json?.sections" class="sections">
          {{ schema.rules_json.sections.join(" / ") }}
        </p>
        <div class="submit-row">
          <button
            class="primary"
            type="button"
            :disabled="!selected.length || !schemaId || compiling"
            @click="compile"
          >
            선택한 원문 {{ selected.length }}건으로 위키 만들기
          </button>
        </div>
        <SourceJobProgress v-if="compileJob" label="위키 만들기 작업" :status="compileJob.status">
          <p v-if="compileNote" class="notice">{{ compileNote }}</p>
          <RouterLink v-if="openPath" :to="openPath">위키 열기</RouterLink>
        </SourceJobProgress>
        <p v-if="compileError" class="save-error" role="alert">{{ compileError }}</p>
      </section>
    </main>
  </AppShell>
</template>

<style scoped>
.reader {
  display: grid;
  /* 넓은 표가 열을 키우지 않고 자기 안에서 가로 스크롤되게 한다 */
  grid-template-columns: minmax(0, 1fr);
  gap: 34px;
}
.panel + .panel {
  padding-top: 28px;
  border-top: 1px solid var(--line);
}
.count {
  margin-left: auto;
  font-size: 13px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.table-wrap {
  overflow-x: auto;
}
table {
  width: 100%;
  /* 좁은 화면에서는 제목을 잘게 꺾지 않고 표만 가로로 스크롤한다 */
  min-width: 560px;
  border-collapse: collapse;
  font-size: 14px;
}
th {
  padding: 8px 10px;
  border-bottom: 1px solid var(--line);
  color: var(--muted);
  font-size: 12px;
  font-weight: 650;
  text-align: left;
  white-space: nowrap;
}
td {
  padding: 10px;
  border-bottom: 1px solid var(--line);
  vertical-align: middle;
}
td:first-child,
th:first-child {
  width: 36px;
}
td label {
  cursor: pointer;
  word-break: keep-all;
}
tr.fresh {
  background: var(--blue-wash);
}
input[type="checkbox"] {
  width: 16px;
  height: 16px;
  accent-color: var(--blue);
}
.type {
  padding: 2px 8px;
  border-radius: 10px;
  background: var(--note);
  font-size: 12px;
  white-space: nowrap;
}
.num {
  color: var(--muted);
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.schema {
  display: grid;
  gap: 6px;
  font-size: 13px;
  font-weight: 600;
}
select {
  max-width: 360px;
  padding: 8px 10px;
  border: 1px solid #d8dad8;
  border-radius: 7px;
  background: #fff;
  font: inherit;
  font-size: 14px;
}
select:focus-visible {
  outline: 2px solid var(--blue);
  outline-offset: 0;
}
.sections {
  margin-top: 8px;
  color: var(--muted);
  font-size: 13px;
}
.submit-row {
  display: flex;
  justify-content: flex-end;
  margin-top: 14px;
}
.primary:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
