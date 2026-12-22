<script setup>
// 비동기 Job 진행 단계. 응답에 퍼센트 필드가 없어 queued → running → succeeded | failed 단계만 보인다.
import { computed, ref } from "vue";
import { isDesktop } from "@/desktop";
import LogViewerPanel from "@/components/LogViewerPanel.vue";

const props = defineProps({
  label: { type: String, required: true },
  status: { type: String, required: true },
});

const STEP = { queued: 0, running: 1, succeeded: 2, failed: 2 };
const steps = computed(() => ["대기", "처리 중", props.status === "failed" ? "실패" : "완료"]);
// 실패 원인은 셸이 가려 둔 sidecar 로그에 있다. 설정 창이 없는 온보딩에서도 보이도록 이 자리에서 펼친다.
// 패널은 role="status" 밖에 두어 로그가 스크린 리더로 읽히지 않게 한다.
const logsShown = ref(false);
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
          :class="{ failed: i === 2 && status === 'failed' }"
          :aria-current="i === STEP[status] ? 'step' : undefined"
        >
          {{ step }}
        </li>
      </ol>
    </div>
    <p v-if="hint" class="hint">{{ hint }}</p>
    <button
      v-if="isDesktop && status === 'failed'"
      type="button"
      class="link"
      :aria-expanded="logsShown"
      @click="logsShown = !logsShown"
    >
      문제 해결 로그 {{ logsShown ? "닫기" : "보기" }}
    </button>
    <slot />
  </div>
  <LogViewerPanel v-if="logsShown && status === 'failed'" />
</template>

<style scoped>
.job {
  display: grid;
  gap: 4px;
  justify-items: start;
  font-size: 13px;
}
.job-head {
  display: flex;
  flex-wrap: wrap;
  gap: 0 16px;
}
b {
  font-weight: 500;
}
ol {
  display: flex;
  gap: 8px;
  padding: 0;
  color: var(--ink-2);
  list-style: none;
}
li + li::before {
  content: "/";
  margin-right: 8px;
  color: var(--ink-3);
  font-weight: 400;
}
li[aria-current] {
  color: var(--ink);
  font-weight: 500;
}
li.failed[aria-current] {
  color: var(--danger);
}
</style>
