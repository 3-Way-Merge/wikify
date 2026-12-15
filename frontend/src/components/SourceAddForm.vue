<script setup>
// S02 (1) 원문 추가: 텍스트·URL·PDF·Notion 한 건이나 로컬 폴더 하나를 보내고 수집 Job이 끝날 때까지 따라간다.
// 입력 칸의 name이 곧 API 필드명이라 폼 값을 그대로 요청 본문으로 쓴다.
import { onUnmounted, ref } from "vue";
import { FilePlus } from "lucide-vue-next";
import { api, errorText, waitForJob } from "@/api/client";
import { invoke, isDesktop } from "@/desktop";
import SourceJobProgress from "@/components/SourceJobProgress.vue";

// 수집됐거나 이미 있던 원문 행 [{id, title, source_type, collected_at?}]
const emit = defineEmits(["collected"]);
const leaving = new AbortController();
onUnmounted(() => leaving.abort());

const TABS = [
  ["notion", "Notion"],
  ["url", "URL"],
  ["pdf", "PDF"],
  ["text", "텍스트"],
  ["local", "로컬 폴더"],
];
const tab = ref("text");
const busy = ref(false);
const job = ref(null);
const error = ref("");
const result = ref("");
// 로컬 폴더 탭: 서버가 허용한 폴더 [{id, name}]. null이면 아직 불러오지 못했다
const folders = ref(null);
const foldersLoading = ref(false);
const folderId = ref("");
const summary = ref(null); // 로컬 폴더 수집의 result_summary

async function loadFolders() {
  foldersLoading.value = true;
  error.value = "";
  try {
    folders.value = (await api("/sources/local-folders/")).results;
    folderId.value = folders.value[0]?.id ?? "";
  } catch (e) {
    error.value = errorText(e);
  } finally {
    foldersLoading.value = false;
  }
}

function pick(id) {
  tab.value = id;
  if (id === "local" && !folders.value && !foldersLoading.value) loadFolders();
}

async function pickFolder() {
  error.value = "";
  try {
    const path = await invoke("pick_local_folder");
    if (!path) return;
    await invoke("start_backend");
    await loadFolders();
  } catch {
    error.value = "폴더를 선택하지 못했습니다.";
  }
}

function send(data) {
  if (tab.value === "notion") {
    return api("/sources/notion/", { method: "POST", body: Object.fromEntries(data) });
  }
  if (tab.value === "local") {
    return api("/sources/local/", { method: "POST", body: Object.fromEntries(data) });
  }
  data.append("source_type", tab.value);
  if (tab.value === "pdf") return api("/sources/upload/", { method: "POST", form: data });
  // URL의 제목은 선택이고, 빈 문자열은 서버가 거부한다
  if (!data.get("title")) data.delete("title");
  return api("/sources/upload/", { method: "POST", body: Object.fromEntries(data) });
}

async function submit(event) {
  const form = event.target;
  const data = new FormData(form);
  // 토큰은 요청에만 싣고 화면에 남기지 않는다
  if (form.elements.notion_token) form.elements.notion_token.value = "";
  // Job을 기다리는 사이 탭을 바꿔도 보낸 종류로 결과를 처리한다
  const local = tab.value === "local";
  // 폼은 로컬 문서의 제목(상대 경로)을 모른다. 목록을 다시 불러오면 실제 제목으로 바뀐다
  const row = local
    ? { source_type: "local_file", title: "로컬 문서" }
    : {
        source_type: tab.value,
        title: data.get("title") || data.get("url") || data.get("page_url"),
      };
  busy.value = true;
  job.value = null;
  error.value = "";
  result.value = "";
  summary.value = null;
  try {
    const accepted = await send(data);
    job.value = accepted;
    const done = await waitForJob(accepted.job_id, (j) => (job.value = j), leaving.signal);
    if (done.status === "failed") {
      error.value = done.error_message.replace(/^[A-Z_]+: /, "");
      return;
    }
    const { source_document_ids: ids, versions_created } = done.result_summary;
    const rows = ids.map((id) => ({ ...row, id, collected_at: done.finished_at }));
    if (local) {
      summary.value = done.result_summary;
      // 신규·변경 문서만 컴파일 후보로 골라 둔다. 하나도 없으면 목록을 건드리지 않는다
      if (ids.length) emit("collected", rows);
      return;
    }
    result.value = versions_created
      ? `원문 ${ids.length}건을 등록했습니다. 아래 목록에서 선택해 두었습니다.`
      : "바뀐 내용이 없어 새 버전을 만들지 않았습니다.";
    emit("collected", rows);
    form.reset();
  } catch (e) {
    if (e.code === "DUPLICATE_SOURCE") {
      error.value = "이미 등록된 원문입니다. 목록에서 기존 원문을 선택해 두었습니다.";
      emit("collected", [{ ...row, id: e.detail.document_id }]);
    } else {
      error.value = errorText(e);
    }
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section aria-labelledby="add-title">
    <header class="side-title">
      <FilePlus :size="20" aria-hidden="true" />
      <h2 id="add-title">원문 추가</h2>
    </header>
    <div class="editor-tabs" role="group" aria-label="원문 종류">
      <button
        v-for="[id, label] in TABS"
        :key="id"
        type="button"
        :aria-pressed="tab === id"
        @click="pick(id)"
      >
        {{ label }}
      </button>
    </div>
    <form @submit.prevent="submit">
      <fieldset :disabled="busy">
        <template v-if="tab === 'notion'">
          <label>
            페이지 URL 또는 ID
            <input name="page_url" required placeholder="https://www.notion.so/…" />
          </label>
          <label>
            Integration 토큰
            <input name="notion_token" type="password" autocomplete="off" required />
            <small>토큰은 이번 요청에만 쓰고 화면에 다시 보이지 않습니다.</small>
          </label>
        </template>
        <template v-else-if="tab === 'local'">
          <div v-if="isDesktop" class="submit-row">
            <button type="button" @click="pickFolder">폴더 선택</button>
          </div>
          <p v-if="foldersLoading" class="hint" role="status">폴더 목록을 불러오는 중입니다.</p>
          <p v-else-if="folders && !folders.length" class="hint">
            <template v-if="isDesktop"> 폴더 선택을 눌러 수집할 폴더를 고르세요. </template>
            <template v-else>
              로컬 폴더 수집이 꺼져 있습니다. 로컬 실행 환경의 <code>.env</code>에서
              <code>LOCAL_SOURCE_ROOTS</code>를 설정하세요.
            </template>
          </p>
          <fieldset v-else-if="folders">
            <legend>워크스페이스</legend>
            <label v-for="f in folders" :key="f.id" class="choice">
              <input v-model="folderId" type="radio" name="folder_id" :value="f.id" required />
              {{ f.name }}
            </label>
            <small>Markdown(.md) 파일을 수집합니다. 파일은 읽기만 합니다.</small>
          </fieldset>
        </template>
        <template v-else>
          <label>
            <span>제목<span v-if="tab === 'url'" class="optional"> (선택)</span></span>
            <input name="title" maxlength="500" :required="tab !== 'url'" />
          </label>
          <label v-if="tab === 'text'">
            본문
            <textarea name="text" rows="7" required></textarea>
          </label>
          <label v-else-if="tab === 'url'">
            URL
            <input name="url" type="url" required placeholder="https://" />
          </label>
          <label v-else>
            PDF 파일 (5MB 이하)
            <input name="file" type="file" accept="application/pdf,.pdf" required />
          </label>
        </template>
        <div v-if="tab !== 'local'" class="submit-row">
          <button class="primary" type="submit">{{ busy ? "수집 중…" : "수집 시작" }}</button>
        </div>
        <div v-else-if="folders?.length" class="submit-row">
          <button class="primary" type="submit">{{ busy ? "가져오는 중…" : "가져오기" }}</button>
        </div>
      </fieldset>
    </form>
    <div aria-live="polite">
      <SourceJobProgress v-if="job" label="수집 작업" :status="job.status">
        <p v-if="result" class="notice">{{ result }}</p>
        <template v-if="summary">
          <p class="notice">
            신규 {{ summary.counts.created }} · 변경 {{ summary.counts.updated }} · 변경 없음
            {{ summary.counts.unchanged }} · 복원 미지원 {{ summary.counts.restored_unsupported }} ·
            제외 {{ summary.counts.excluded }} · 실패 {{ summary.counts.failed }} (탐색
            {{ summary.counts.scanned }})
          </p>
          <p v-if="summary.counts.restored_unsupported > 0" class="notice">
            기존 수집본이 유지되며, 로컬 파일과 DB의 현재 내용이 다를 수 있습니다.
          </p>
          <p v-if="summary.limit_reached" class="notice">
            상한(파일 100개·합계 20MiB)을 넘은 파일은 가져오지 않았습니다.
          </p>
        </template>
      </SourceJobProgress>
    </div>
    <p v-if="error" class="save-error" role="alert">
      {{ error }}
      <button v-if="tab === 'local' && !folders" type="button" @click="loadFolders">
        다시 시도
      </button>
    </p>
  </section>
</template>

<style scoped>
fieldset {
  display: grid;
  gap: 14px;
  margin: 0;
  padding: 0;
  border: 0;
  min-width: 0;
}
label {
  display: grid;
  gap: 6px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
}
input:not([type="file"], [type="radio"]),
textarea {
  width: 100%;
  padding: 9px 11px;
  border: 1px solid #d8dad8;
  border-radius: 7px;
  background: #fff;
  font: inherit;
  font-size: 14px;
  font-weight: 400;
}
textarea {
  resize: vertical;
  line-height: 1.6;
}
input:focus-visible,
textarea:focus-visible {
  outline: 2px solid var(--blue);
  outline-offset: 0;
}
input[type="file"] {
  font-size: 13px;
  font-weight: 400;
}
legend {
  margin-bottom: 6px;
  font-size: 13px;
  font-weight: 600;
}
.choice {
  display: flex;
  align-items: center;
  gap: 8px;
  font-weight: 400;
  overflow-wrap: anywhere;
}
.hint {
  font-size: 13px;
  color: var(--muted);
}
.save-error button {
  display: inline;
  margin-left: 6px;
}
small,
.optional {
  color: var(--muted);
  font-weight: 400;
}
.submit-row {
  display: flex;
  justify-content: flex-end;
}
.primary:disabled {
  opacity: 0.6;
  cursor: progress;
}
</style>
