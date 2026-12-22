<script setup>
// 문제 해결 로그: 셸이 가려서 기록한 sidecar 로그(현재·직전 실행)와 최근 작업 요약 (docs/SPEC.md §1).
// 로그는 Rust IPC로 바로 읽어 엔진이 멈춰도 보인다. 작업 요약만 엔진 API를 부른다.
import { computed, onMounted, ref, watch } from "vue";
import { invoke } from "@/desktop";
import { api } from "@/api/client";
import { formatDateTime } from "@/lib/format";

const JOB = {
  collect: "수집",
  compile: "위키 만들기",
  dreaming: "Dreaming",
  compact: "다듬기",
  reindex: "재색인",
  topic: "토픽",
};
const STATUS = { queued: "대기", running: "처리 중", succeeded: "완료", failed: "실패" };
const PROBLEM = /ERROR|WARNING|CRITICAL|Traceback|(Error|Exception)\b|^\[wikify\]/;

// undefined는 읽는 중, null은 실패다.
const logs = ref(),
  jobs = ref(),
  tab = ref("current"),
  problemsOnly = ref(false),
  note = ref(""),
  view = ref(null);
const text = computed(() => {
  const all = logs.value?.[tab.value] ?? "";
  return problemsOnly.value
    ? all
        .split("\n")
        .filter((line) => PROBLEM.test(line))
        .join("\n")
    : all;
});

// 엔진이 응답하지 않아도 로그는 바로 보이도록 둘을 따로 읽는다.
function load() {
  note.value = "";
  logs.value = jobs.value = undefined;
  invoke("get_logs").then(
    (result) => (logs.value = result),
    () => (logs.value = null)
  );
  api("/jobs/").then(
    (result) => (jobs.value = result),
    () => (jobs.value = null)
  );
}
// 클릭 처리 안에서 바로 써야 WebView가 클립보드 쓰기를 허용한다. 실패하면 직접 복사하도록 선택해 둔다.
function copy() {
  navigator.clipboard.writeText(text.value).then(
    () => (note.value = "보이는 로그를 복사했습니다."),
    () => {
      window.getSelection().selectAllChildren(view.value);
      note.value = "복사하지 못했습니다. 선택된 로그를 직접 복사하세요.";
    }
  );
}
function openFolder() {
  invoke("open_log_dir").catch(() => (note.value = "로그 폴더를 열지 못했습니다."));
}
// 방금 난 오류는 끝에 있다. 작업 목록이 늦게 와도 로그 폭이 바뀌므로 다시 내린다
watch([text, jobs], () => view.value?.scrollTo(0, view.value.scrollHeight), { flush: "post" });
onMounted(load);
</script>

<template>
  <!-- 작업 진행 안내(role="status") 안에서 펼쳐도 로그를 소리 내어 읽지 않게 한다 -->
  <section class="logs" aria-live="off">
    <div class="bar">
      <span role="tablist" aria-label="실행 회차">
        <button
          v-for="(label, name) in { current: '현재 실행', previous: '직전 실행' }"
          :key="name"
          type="button"
          role="tab"
          class="btn"
          :aria-selected="tab === name"
          @click="tab = name"
        >
          {{ label }}
        </button>
      </span>
      <label><input v-model="problemsOnly" type="checkbox" />ERROR·WARNING만</label>
    </div>
    <pre ref="view" tabindex="0" aria-label="로그 내용">{{
      logs === undefined
        ? "불러오는 중…"
        : logs
          ? text || "기록이 없습니다."
          : "로그 파일을 읽지 못했습니다."
    }}</pre>
    <div class="bar">
      <button type="button" class="btn" @click="load">새로고침</button>
      <button type="button" class="btn" :disabled="!text" @click="copy">로그 복사</button>
      <button type="button" class="btn" @click="openFolder">로그 폴더 열기</button>
    </div>
    <p v-if="note" role="status">{{ note }}</p>
    <h3>최근 작업</h3>
    <p v-if="jobs === undefined">불러오는 중…</p>
    <p v-else-if="!jobs">엔진이 응답하지 않아 작업 기록을 불러오지 못했습니다.</p>
    <p v-else-if="!jobs.length">작업 기록이 없습니다.</p>
    <ol v-else>
      <li v-for="job in jobs" :key="job.job_id" :class="{ failed: job.status === 'failed' }">
        {{ JOB[job.job_type] || job.job_type }} · {{ STATUS[job.status] || job.status }} ·
        {{ formatDateTime(job.finished_at || job.started_at) }}
        <small v-if="job.error_message">{{ job.error_message }}</small>
      </li>
    </ol>
  </section>
</template>

<style scoped>
/* 원문 화면 하단 바에서 펼쳐도 아래 버튼을 창 밖으로 밀어내지 않게 높이를 제한한다 */
.logs {
  display: grid;
  grid-auto-rows: max-content;
  gap: 8px;
  max-height: 60vh;
  overflow: auto;
}
.bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
label {
  display: flex;
  gap: 4px;
}
[aria-selected="true"] {
  font-weight: 600;
}
pre {
  max-height: 280px;
  margin: 0;
  padding: 8px;
  overflow: auto;
  background: var(--inset);
  border-radius: var(--radius);
  font: 12px/1.5 var(--mono);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
h3 {
  font-size: 14px;
}
ol {
  display: grid;
  gap: 4px;
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: 13px;
}
li.failed {
  color: var(--danger);
}
small {
  display: block;
  color: var(--ink-2);
}
</style>
