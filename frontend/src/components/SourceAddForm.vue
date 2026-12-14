<script setup>
// S02 (1) 원문 추가: 텍스트·URL·PDF·Notion 한 건을 보내고 수집 Job이 끝날 때까지 따라간다.
// 입력 칸의 name이 곧 API 필드명이라 폼 값을 그대로 요청 본문으로 쓴다.
import { ref } from "vue";
import { FilePlus } from "lucide-vue-next";
import { ApiError, api, waitForJob } from "@/api/client";
import SourceJobProgress from "@/components/SourceJobProgress.vue";

// 수집됐거나 이미 있던 원문 행 [{id, title, source_type, collected_at?}]
const emit = defineEmits(["collected"]);

const TABS = [
  ["text", "텍스트"],
  ["url", "URL"],
  ["pdf", "PDF"],
  ["notion", "Notion"],
];
const tab = ref("text");
const busy = ref(false);
const job = ref(null);
const error = ref("");
const result = ref("");

const texts = (v) => (typeof v === "string" ? [v] : Object.values(v ?? {}).flatMap(texts));

function errorText(e) {
  if (!(e instanceof ApiError)) return "서버에 연결할 수 없습니다. 잠시 후 다시 시도하세요.";
  // DRF 검증 오류는 message가 영어 기본 문구라 detail의 사유를 보여 준다
  if (e.code === "INVALID") return texts(e.detail).join(" ") || e.message;
  return e.message;
}

function send(data) {
  if (tab.value === "notion") {
    return api("/sources/notion/", { method: "POST", body: Object.fromEntries(data) });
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
  const row = {
    source_type: tab.value,
    title: data.get("title") || data.get("url") || data.get("page_url"),
  };
  busy.value = true;
  job.value = null;
  error.value = "";
  result.value = "";
  try {
    const accepted = await send(data);
    job.value = accepted;
    const done = await waitForJob(accepted.job_id, (j) => (job.value = j));
    if (done.status === "failed") {
      error.value = done.error_message.replace(/^[A-Z_]+: /, "");
      return;
    }
    const { source_document_ids: ids, versions_created } = done.result_summary;
    result.value = versions_created
      ? `원문 ${ids.length}건을 등록했습니다. 아래 목록에서 선택해 두었습니다.`
      : "바뀐 내용이 없어 새 버전을 만들지 않았습니다.";
    emit(
      "collected",
      ids.map((id) => ({ ...row, id, collected_at: done.finished_at }))
    );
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
        @click="tab = id"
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
        <div class="submit-row">
          <button class="primary" type="submit">{{ busy ? "수집 중…" : "수집 시작" }}</button>
        </div>
      </fieldset>
    </form>
    <SourceJobProgress v-if="job" label="수집 작업" :status="job.status">
      <p v-if="result" class="notice">{{ result }}</p>
    </SourceJobProgress>
    <p v-if="error" class="save-error" role="alert">{{ error }}</p>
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
input:not([type="file"]),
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
