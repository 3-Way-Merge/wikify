<script setup>
import SchemaSetup from "@/components/SchemaSetup.vue";
// S02 원문 목록·등록·컴파일: 목록에서 원문을 고르고 아래 막대에서 위키를 만든다. 등록 폼은 우측 패널로 연다.
import { computed, onMounted, onUnmounted, ref } from "vue";
import { onBeforeRouteLeave, RouterLink, useRouter } from "vue-router";
import { X } from "lucide-vue-next";
import { api, apiAll, errorText, waitForJob } from "@/api/client";
import { formatDateTime } from "@/lib/format";
import { usePagesStore } from "@/stores/pages";
import AppShell from "@/components/AppShell.vue";
import SourceAddForm from "@/components/SourceAddForm.vue";
import SourceJobProgress from "@/components/SourceJobProgress.vue";
import SchemaRulesForm, { rulesValid } from "@/components/SchemaRulesForm.vue";

const router = useRouter();
const pages = usePagesStore();

const TYPE_LABEL = {
  notion: "Notion",
  url: "URL",
  pdf: "PDF",
  text: "텍스트",
  topic_auto: "토픽",
  local_file: "로컬 문서",
};

const sources = ref([]);
const listState = ref("loading"); // loading | ok | error
const listError = ref("");
// 이 화면에서 수집한 원문. 목록 API가 실패해도 컴파일할 수 있게 따로 둔다
const sessionRows = ref([]);
const selected = ref([]);
const fresh = ref([]);

const schemas = ref(null);
const schemasFailed = ref(false);
const schemaId = ref("");
// 스키마 편집 패널: 고른 스키마 rules_json의 사본. null이면 닫힘
const editing = ref(null);
const savingSchema = ref(false);
const schemaError = ref("");
const schemaNote = ref("");

const compileJob = ref(null);
const compiling = ref(false);
const compileError = ref("");
const compileNote = ref("");
const openPath = ref("");

// 원문 추가 패널. 원문이 하나도 없으면 처음부터 열어 둔다 (onMounted)
const adding = ref(false);

// 원문 삭제: 확인 단계 → 한 건씩 삭제 → 인용된 원문은 관련 위키 재구성 Job을 기다린다
const confirming = ref(false);
const removing = ref(false);
const removeJob = ref(null);
const removeNote = ref("");
const removeError = ref("");
const hasProposals = ref(false);
// 이 원문만 인용한 위키 문서(고아): 이력을 남기고 목록에서 빼기(hide) 또는 이력까지 지우기(purge)
const orphanMode = ref("hide");
// 삭제 확인이 열리면 누른 버튼 대신 [취소]로 포커스를 옮긴다
const vFocus = { mounted: (el) => el.focus() };

// 화면을 떠나면 폴링을 멈추고, 끝난 컴파일이 사용자를 끌고 가지 않게 한다
const leaving = new AbortController();
onBeforeRouteLeave(
  () =>
    !removing.value ||
    window.confirm("이미 요청한 삭제는 계속됩니다. 남은 삭제를 중단하고 이 화면을 떠날까요?")
);
onUnmounted(() => leaving.abort());

const rows = computed(() => {
  const listed = new Set(sources.value.map((s) => s.id));
  return [...sessionRows.value.filter((r) => !listed.has(r.id)), ...sources.value];
});
const topicPicked = computed(() =>
  rows.value.some((r) => r.source_type === "topic_auto" && selected.value.includes(r.id))
);
const schema = computed(() => schemas.value?.find((s) => s.id === schemaId.value));

async function loadSources() {
  try {
    sources.value = await apiAll("/sources/");
    listState.value = "ok";
  } catch (e) {
    listState.value = "error";
    listError.value = errorText(e);
  }
}

async function loadSchemas() {
  try {
    schemas.value = (await api("/schemas/")).results;
    const preset = schemas.value.find((s) => s.name === "개념 위키") ?? schemas.value[0];
    schemaId.value = preset?.id ?? "";
  } catch {
    schemasFailed.value = true;
  }
}

const imported = ref(null);
function onCollected(found, summary) {
  imported.value = summary?.collection_job_id ? { rows: found, summary } : null;
  if (imported.value) adding.value = false;
  const known = new Set(rows.value.map((r) => r.id));
  sessionRows.value = [...found.filter((r) => !known.has(r.id)), ...sessionRows.value];
  const ids = found.map((r) => r.id);
  selected.value = [...new Set([...selected.value, ...ids])];
  fresh.value = ids;
  loadSources();
}

function editSchema() {
  adding.value = false;
  schemaError.value = "";
  schemaNote.value = "";
  // 새 키가 없는 예전 행은 기본값으로 채운다
  editing.value = {
    summary_depth: "balanced",
    section_mode: "fixed",
    focus_keywords: [],
    ...JSON.parse(JSON.stringify(schema.value.rules_json)),
  };
}

async function saveSchema() {
  savingSchema.value = true;
  schemaError.value = "";
  try {
    const old = schemaId.value;
    const row = await api(`/schemas/${old}/`, {
      method: "PUT",
      body: { rules_json: editing.value },
    });
    schemas.value = schemas.value.map((s) => (s.id === old ? row : s));
    schemaId.value = row.id;
    editing.value = null;
    schemaNote.value = `${row.name} revision ${row.revision}로 저장했습니다.`;
  } catch (e) {
    schemaError.value = errorText(e);
  } finally {
    savingSchema.value = false;
  }
}

async function compile() {
  compiling.value = true;
  schemaNote.value = "";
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
    const done = await waitForJob(accepted.job_id, (j) => (compileJob.value = j), leaving.signal);
    if (done.status === "failed") {
      const reason = done.error_message.replace(/^[A-Z_]+: /, "");
      compileError.value = `${reason} 기존 위키는 바뀌지 않았습니다.`;
      return;
    }
    await pages.load();
    if (leaving.signal.aborted) return;
    const firstId = done.result_summary.wiki_page_ids[0];
    const page = pages.pages.find((p) => p.id === firstId) ?? pages.pages[0];
    const failed = done.result_summary.failed_pages;
    const { pages_created: created, pages_updated: updated } = done.result_summary;
    // 처음 만든 때만 곧바로 연다. 다시 만들었으면 무엇이 바뀌었는지 먼저 알린다
    if (page && !failed.length && created && !updated) return router.push(`/wiki/${page.slug}`);
    openPath.value = page ? `/wiki/${page.slug}` : "";
    const edited = failed.filter((f) => f.error_code === "USER_EDITED");
    const rejected = failed.filter((f) => f.error_code !== "USER_EDITED");
    const notes = [];
    if (edited.length)
      notes.push(
        `직접 편집한 문서 ${edited.length}개는 덮어쓰지 않았습니다: ${edited.map((f) => pages.bySlug[f.slug]?.title ?? f.slug).join(", ")}. 새 내용은 그 문서를 직접 편집해 넣으세요.`
      );
    if (rejected.length)
      notes.push(
        `${rejected.length}개 문서는 반영하지 않았습니다: ${rejected.map((f) => `${f.slug}(${f.error_code})`).join(", ")}.`
      );
    if (created + updated)
      notes.push(`새 문서 ${created}개, 바뀐 문서 ${updated}개를 위키에 저장했습니다.`);
    compileNote.value = notes.join(" ") || "바뀐 문서가 없습니다.";
  } catch (e) {
    compileJob.value = null; // 상태를 알 수 없는데 '처리 중'으로 남지 않게 한다
    compileError.value = errorText(e);
  } finally {
    compiling.value = false;
  }
}

async function removeSelected() {
  confirming.value = false;
  removing.value = true;
  removeJob.value = null;
  removeNote.value = "";
  removeError.value = "";
  schemaNote.value = "";
  hasProposals.value = false;
  const gone = [];
  const failed = [];
  const mode = orphanMode.value;
  let archived = 0;
  let orphans = 0;
  try {
    // 원문 삭제는 위키 작업 중에 막히므로(409), 한 건씩 보내고 재구성 Job이 끝난 뒤 다음으로 간다
    for (const id of [...selected.value]) {
      leaving.signal.throwIfAborted();
      const res = await api(`/sources/${id}/?orphans=${mode}`, { method: "DELETE" });
      gone.push(id);
      if (imported.value?.rows.some((row) => row.id === id)) imported.value = null;
      if (res.result === "archived") archived += 1;
      orphans += res.orphan_pages;
      if (!res.job_id) continue;
      removeJob.value = res;
      const done = await waitForJob(res.job_id, (j) => (removeJob.value = j), leaving.signal);
      if (done.status === "failed") {
        removeError.value = `관련 위키를 다시 구성하지 못했습니다. ${done.error_message.replace(/^[A-Z_]+: /, "")}`;
        break;
      }
      if (done.result_summary.proposals_created) hasProposals.value = true;
      failed.push(...done.result_summary.failed_pages);
    }
  } catch (e) {
    removeJob.value = null;
    removeError.value = errorText(e);
  } finally {
    removing.value = false;
  }
  if (gone.length) pages.load().catch(() => {});
  if (leaving.signal.aborted) return;
  selected.value = selected.value.filter((id) => !gone.includes(id));
  fresh.value = fresh.value.filter((id) => !gone.includes(id));
  sessionRows.value = sessionRows.value.filter((r) => !gone.includes(r.id));
  sources.value = sources.value.filter((r) => !gone.includes(r.id));
  if (!gone.length) return;
  const notes = [`${gone.length}건을 삭제했습니다.`];
  if (archived) notes.push(`그중 ${archived}건은 위키가 인용했거나 토픽이 모은 글이라 숨겼습니다.`);
  if (orphans)
    notes.push(
      mode === "purge"
        ? `이 원문만 인용한 위키 문서 ${orphans}개를 이력까지 지웠습니다.`
        : `이 원문만 인용한 위키 문서 ${orphans}개를 목록에서 뺐습니다. 이전 버전은 기록으로만 남습니다.`
    );
  if (hasProposals.value)
    notes.push("관련 문서의 재구성 제안을 수락해야 위키와 검색에 반영됩니다.");
  if (failed.length)
    notes.push(
      `${failed.length}개 문서는 다시 구성하지 못했습니다: ${failed.map((f) => `${f.slug}(${f.error_code})`).join(", ")}. 해당 문서에서 문서 다듬기를 실행하면 다시 시도합니다.`
    );
  removeNote.value = notes.join(" ");
}

onMounted(async () => {
  loadSchemas();
  await loadSources();
  // 첫 실행 안내에서 방금 가져온 원문은 골라 둔 채로 연다
  const listed = new Set(sources.value.map((s) => s.id));
  const picked = (history.state?.picked ?? []).filter(
    (id) => listState.value !== "ok" || listed.has(id)
  );
  const kept = history.state?.imported;
  if (kept?.rows.every((r) => listed.has(r.id))) imported.value = kept;
  if (picked.length) {
    selected.value = [...picked];
    fresh.value = [...picked];
  } else if (listState.value === "ok" && !sources.value.length) adding.value = true;
});
</script>

<template>
  <AppShell :panel-open="adding || !!editing">
    <template #crumbs>
      <strong>원문</strong>
    </template>
    <template #actions>
      <button
        type="button"
        class="btn"
        data-panel="add"
        :aria-pressed="adding"
        :disabled="confirming || removing"
        @click="
          adding = !adding;
          editing = null;
        "
      >
        원문 추가
      </button>
    </template>

    <main class="page">
      <div class="doc">
        <h1 class="doc-title">원문</h1>
        <SchemaSetup
          v-if="imported"
          :key="imported.summary.collection_job_id"
          v-bind="imported"
          @compiled="router.push('/wiki')"
        />
        <p v-if="listState === 'loading'" class="doc-meta skeleton" aria-hidden="true">
          <i style="width: 32px"></i>
        </p>
        <p v-else-if="listState === 'ok'" class="doc-meta">{{ rows.length }}건</p>
        <template v-if="listState === 'loading'">
          <p class="sr-only" role="status">원문 목록을 불러오는 중입니다.</p>
          <div class="table-wrap skeleton" aria-hidden="true">
            <div v-for="w in [0, 64, 48, 72, 40]" :key="w" class="skeleton-row">
              <template v-if="w">
                <i class="box"></i>
                <i :style="{ width: `${w}%` }"></i>
                <i class="end"></i>
              </template>
            </div>
          </div>
        </template>
        <p v-else-if="listState === 'error'" class="save-error" role="alert">
          원문 목록을 불러오지 못했습니다. {{ listError }}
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
                    :disabled="confirming || removing"
                    type="checkbox"
                    :value="row.id"
                  />
                </td>
                <td>
                  <label :for="`source-${row.id}`">{{ row.title }}</label>
                </td>
                <td class="meta">{{ TYPE_LABEL[row.source_type] ?? row.source_type }}</td>
                <td class="meta">{{ formatDateTime(row.collected_at) || "–" }}</td>
                <td class="meta">
                  {{ row.latest_version_no ? `v${row.latest_version_no}` : "–" }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </main>

    <footer class="compile" aria-label="위키 만들기">
      <div
        v-if="
          compileJob ||
          compileError ||
          confirming ||
          removeJob ||
          removeNote ||
          removeError ||
          schemaNote
        "
        class="compile-status"
      >
        <SourceJobProgress v-if="compileJob" label="위키 만들기 작업" :status="compileJob.status">
          <p v-if="compileNote" class="notice">{{ compileNote }}</p>
          <RouterLink v-if="openPath" class="link" :to="openPath">위키 열기</RouterLink>
        </SourceJobProgress>
        <p v-if="compileError" class="save-error" role="alert">{{ compileError }}</p>
        <p v-if="confirming" class="notice">
          위키가 인용한 원문은 숨기고, 다른 원문도 인용하는 문서는 남은 원문으로 재구성 제안을
          만듭니다. 제안을 수락해야 위키와 검색에 반영됩니다. 인용되지 않은 원문은 바로 지워집니다.
          <template v-if="topicPicked">
            토픽이 모은 글은
            {{
              orphanMode === "purge"
                ? "지우면 다음 수집 때 다시 들어올 수 있습니다."
                : "다시 들어오지 않게 숨깁니다."
            }}
          </template>
          숨긴 원문은 다시 수집할 수 없고, 나중에 완전 삭제로 바꿀 수도 없습니다.
          <br />
          이 원문만 인용한 문서는
          {{
            orphanMode === "purge"
              ? "직접 쓴 메모를 포함한 모든 버전과 제안, 그 문서를 인용한 챗 기록까지 되돌릴 수 없게 지웁니다."
              : "목록과 검색에서 바로 빠집니다. 직접 쓴 메모를 포함한 이전 버전은 기록으로만 남고 다시 열 수는 없습니다."
          }}
        </p>
        <SourceJobProgress
          v-if="removeJob"
          label="관련 위키 재구성 작업"
          :status="removeJob.status"
        />
        <p v-if="removeNote" class="notice" role="status">
          {{ removeNote }}
          <RouterLink v-if="hasProposals" class="link" to="/proposals">제안 검토하기</RouterLink>
        </p>
        <p v-if="removeError" class="save-error" role="alert">{{ removeError }}</p>
        <p v-if="schemaNote" class="notice" role="status">{{ schemaNote }}</p>
      </div>
      <div class="form bare compile-row">
        <p v-if="schemasFailed" class="save-error" role="alert">
          스키마 목록을 불러오지 못했습니다.
        </p>
        <p v-else-if="schemas && !schemas.length" class="save-error">
          사용할 스키마가 없습니다. 프리셋이 적재되지 않았습니다.
        </p>
        <label v-else>
          스키마
          <select v-model="schemaId" :disabled="compiling || !!editing">
            <option v-for="s in schemas" :key="s.id" :value="s.id">
              {{ s.name }} (revision {{ s.revision }})
            </option>
          </select>
        </label>
        <button
          v-if="schemas?.length"
          type="button"
          class="btn"
          data-panel="schema"
          :aria-pressed="!!editing"
          :disabled="compiling || !schema"
          @click="editing ? (editing = null) : editSchema()"
        >
          스키마 편집
        </button>
        <p class="hint sections">
          <template v-if="schema?.rules_json?.sections">
            {{ schema.rules_json.sections.join(" / ") }}
          </template>
        </p>
        <div v-if="confirming" class="confirm" role="group" aria-label="원문 삭제 확인">
          <span>{{ selected.length }}건을 삭제할까요?</span>
          <fieldset>
            <legend>이 원문만 인용한 위키 문서는</legend>
            <label
              ><input v-model="orphanMode" type="radio" name="orphans" value="hide" />목록에서
              빼기</label
            >
            <label
              ><input v-model="orphanMode" type="radio" name="orphans" value="purge" />이력까지
              삭제</label
            >
          </fieldset>
          <button type="button" class="btn btn-danger" @click="removeSelected">
            {{ orphanMode === "purge" ? "완전 삭제" : "삭제" }}
          </button>
          <button v-focus type="button" class="btn" @click="confirming = false">취소</button>
        </div>
        <template v-else>
          <button
            type="button"
            class="btn"
            :disabled="!selected.length || adding || compiling || removing"
            @click="
              orphanMode = 'hide';
              confirming = true;
            "
          >
            삭제
          </button>
          <button
            type="button"
            :class="['btn', imported ? 'btn-outline' : 'btn-primary']"
            :disabled="!selected.length || !schemaId || compiling || removing"
            @click="compile"
          >
            {{ selected.length ? `${selected.length}건으로 위키 만들기` : "위키 만들기" }}
          </button>
        </template>
      </div>
    </footer>

    <template #panel>
      <template v-if="editing">
        <header class="panel-head">
          <h2>스키마 편집</h2>
          <button type="button" class="btn btn-icon" aria-label="패널 닫기" @click="editing = null">
            <X :size="16" />
          </button>
        </header>
        <div class="panel-scroll">
          <fieldset class="form" :disabled="savingSchema">
            <p class="notice">
              수정한 스키마는 다음 컴파일부터 적용되며, 기존 문서는 문서 다듬기(Compaction)로 반영할
              수 있습니다.
            </p>
            <SchemaRulesForm v-model="editing" />
            <p v-if="schemaError" class="save-error" role="alert">{{ schemaError }}</p>
            <div class="form-actions">
              <button
                type="button"
                class="btn btn-primary"
                :disabled="!rulesValid(editing)"
                @click="saveSchema"
              >
                저장
              </button>
              <button type="button" class="btn" @click="editing = null">취소</button>
            </div>
          </fieldset>
        </div>
      </template>
      <!-- 수집 중인 폼 상태가 사라지지 않게 원문 추가는 숨기기만 한다 -->
      <header v-show="!editing" class="panel-head">
        <h2>원문 추가</h2>
        <button type="button" class="btn btn-icon" aria-label="패널 닫기" @click="adding = false">
          <X :size="16" />
        </button>
      </header>
      <SourceAddForm v-show="!editing" class="panel-scroll" @collected="onCollected" />
    </template>
  </AppShell>
</template>

<style scoped>
.doc > .empty,
.doc > .save-error {
  margin-top: 32px;
}
.table-wrap {
  margin-top: 32px;
  overflow-x: auto;
}
table {
  width: 100%;
  /* 좁은 화면에서는 제목을 잘게 꺾지 않고 표만 가로로 스크롤한다 */
  min-width: 560px;
  border-collapse: collapse;
}
th,
td {
  height: 36px;
  padding: 0 12px;
  border-bottom: 1px solid var(--hairline);
  text-align: left;
  white-space: nowrap;
}
th {
  border-color: var(--line);
  color: var(--ink-2);
  font-size: 12px;
  font-weight: 500;
}
/* 체크박스는 화면 제목과 같은 왼쪽 선에, 마지막 칸은 오른쪽 선에 맞춘다 */
th:first-child,
td:first-child {
  padding: 0 8px 0 0;
  /* 체크박스를 칸 가운데 줄에 맞춘다 */
  line-height: 0;
}
th:nth-child(2),
td:nth-child(2) {
  width: 100%;
  padding-left: 0;
  white-space: normal;
  word-break: keep-all;
}
th:last-child,
td:last-child {
  padding-right: 0;
  text-align: right;
}
td label {
  display: block;
  padding: 8px 0;
}
/* 불러오는 동안의 표: 머리줄과 같은 높이·선으로 줄을 깔고, 체크박스·제목·마지막 칸 자리에 막대를 둔다 */
.skeleton-row {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 36px;
  border-bottom: 1px solid var(--hairline);
}
.skeleton-row:first-child {
  border-color: var(--line);
}
.skeleton-row .box {
  width: 16px;
  height: 16px;
  padding: 0;
}
.skeleton-row .end {
  width: 24px;
  margin-left: auto;
}
.meta {
  color: var(--ink-2);
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}
tr.fresh {
  background: var(--accent-tint);
}
/* 고른 원문으로 위키를 만드는 막대: 본문 스크롤 밖, 창 아래에 붙는다. 윗선이 사이드바 계정 줄의 윗선과 이어진다 */
.compile {
  flex: none;
  padding: 0 8px 0 16px;
  border-top: 1px solid var(--hairline);
}
.compile-status {
  display: grid;
  gap: 8px;
  padding: 12px 0 4px;
}
.compile-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 12px;
  min-height: calc(var(--bar) - 1px);
  padding-block: 4px;
}
.sections {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.compile-row .save-error {
  flex: 1;
}
.confirm {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
}
.confirm span {
  margin-right: 4px;
}
.confirm fieldset {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0 4px 0 0;
  padding: 0;
  border: none;
}
.confirm legend {
  float: left;
  padding: 0;
}
.confirm label {
  display: flex;
  align-items: center;
  gap: 4px;
  white-space: nowrap;
}
</style>
