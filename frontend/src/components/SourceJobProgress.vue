<script setup>
// 비동기 Job 진행 단계. 응답에 퍼센트 필드가 없어 queued → running → succeeded | failed 단계만 보인다.
import { computed } from "vue";

const props = defineProps({
  label: { type: String, required: true },
  status: { type: String, required: true },
});

const STEP = { queued: 0, running: 1, succeeded: 2, failed: 2 };
const steps = computed(() => ["대기", "처리 중", props.status === "failed" ? "실패" : "완료"]);
const hint = computed(
  () => ({ queued: "대기 중…", running: "처리 중… 창을 닫아도 작업은 계속됩니다." })[props.status]
);
</script>

<template>
  <div class="job" role="status">
    <div class="job-head">
      <b>{{ label }}</b>
      <ol>
        <li
          v-for="(step, i) in steps"
          :key="i"
          :class="{ done: i < STEP[status], failed: i === 2 && status === 'failed' }"
          :aria-current="i === STEP[status] ? 'step' : undefined"
        >
          {{ step }}
        </li>
      </ol>
    </div>
    <p v-if="hint" class="hint">{{ hint }}</p>
    <slot />
  </div>
</template>

<style scoped>
.job {
  margin-top: 14px;
  padding: 12px 14px;
  border-radius: var(--round);
  background: var(--rail);
  font-size: 13px;
}
.job-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 14px;
}
ol {
  display: flex;
  gap: 4px;
  list-style: none;
  padding: 0;
}
li {
  padding: 2px 9px;
  border-radius: 10px;
  color: var(--muted);
}
li.done {
  color: var(--text);
}
li[aria-current] {
  background: var(--blue-wash);
  color: var(--blue);
  font-weight: 650;
}
li.failed[aria-current] {
  background: #faeee8;
  color: #883a1c;
}
.hint {
  margin-top: 6px;
  color: var(--muted);
}
</style>
