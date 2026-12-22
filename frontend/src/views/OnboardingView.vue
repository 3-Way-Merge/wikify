<script setup>
import SchemaSetup from "@/components/SchemaSetup.vue";
// 데스크톱 첫 실행 안내: 원문이 하나도 없을 때 Notion 페이지나 Markdown 폴더 하나를 가져오게 한다.
// 수집만 하고, LLM을 부르는 위키 만들기는 원문 화면에서 사용자가 직접 누른다.
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { Check, ChevronLeft, ChevronRight, FileText, FolderOpen } from "lucide-vue-next";
import { invoke, isDesktop, ONBOARDED_KEY } from "@/desktop";
import SourceAddForm from "@/components/SourceAddForm.vue";

const router = useRouter();

const KINDS = {
  notion: {
    icon: FileText,
    label: "Notion 페이지",
    desc: "Integration 토큰으로 하위 페이지를 확인하고 선택합니다.",
    lead: "Notion의 연결(Integration)에서 토큰을 만들고, 가져올 페이지에 그 연결을 추가한 뒤 주소와 토큰을 넣으세요. 토큰은 따로 동의하지 않으면 저장하지 않습니다.",
  },
  local: {
    icon: FolderOpen,
    label: "Markdown 폴더",
    desc: "폴더 안의 .md 파일을 가져옵니다. 파일은 바꾸지 않습니다.",
    lead: "폴더를 고르면 그 안의 .md 파일을 가져옵니다. 한 번에 파일 100개, 합계 20MiB까지 가져옵니다.",
  },
};

const kind = ref(""); // 고른 원문 종류. 비어 있으면 고르는 단계
const collected = ref(null); // 가져온 원문 행 [{id, ...}]
const summary = ref(null); // 선택 수집 또는 폴더 수집 요약
const form = ref(null);
// 수집·엔진 재시작 중에 폼을 떠나면 결과를 놓치거나 멈춘 엔진에 요청하게 되므로 이동을 잠근다
const setup = ref(null);
const working = computed(() => !!form.value?.working || !!setup.value?.busy);
const needsKey = ref(false);
const heading = ref(null);

const title = computed(() => {
  if (collected.value) return `원문 ${collected.value.length}건을 가져왔습니다`;
  if (kind.value) return `${KINDS[kind.value].label} 가져오기`;
  return "무엇부터 정리할까요?";
});

// 단계가 바뀌면 제목으로 초점을 옮겨, 화면 낭독기가 새 단계를 처음부터 읽게 한다
watch([kind, collected], () => nextTick(() => heading.value?.focus()));

onMounted(async () => {
  if (!isDesktop) return;
  try {
    needsKey.value = !(await invoke("get_settings")).has_llm_api_key;
  } catch {
    // 키 안내만 빠진다
  }
});

function onCollected(rows, result = null) {
  collected.value = rows;
  summary.value = result;
}

// 정리 단계를 남기고 나가도 원문 화면에서 이어 할 수 있게 가져온 결과를 넘긴다
function toSources() {
  const imported = summary.value?.collection_job_id
    ? JSON.parse(JSON.stringify({ rows: collected.value, summary: summary.value }))
    : null;
  finish({ name: "sources", state: { picked: collected.value.map((r) => r.id), imported } });
}

function finish(to) {
  localStorage.setItem(ONBOARDED_KEY, "1");
  router.replace(to);
}
</script>

<template>
  <div class="welcome">
    <main class="column" aria-labelledby="welcome-title">
      <img class="mark" src="/app-icon.png" alt="" />

      <button
        v-if="kind && !collected"
        type="button"
        class="btn back"
        :disabled="working"
        @click="kind = ''"
      >
        <ChevronLeft :size="16" aria-hidden="true" />다른 방법 고르기
      </button>
      <h1 id="welcome-title" ref="heading" class="doc-title minor" tabindex="-1">
        <Check v-if="collected" :size="22" class="done" aria-hidden="true" />{{ title }}
      </h1>

      <template v-if="collected">
        <SchemaSetup
          v-if="summary?.collection_job_id"
          ref="setup"
          :rows="collected"
          :summary="summary"
          @compiled="finish({ name: 'wiki' })"
        />
        <p v-else class="lead">
          원문 화면에서 방금 가져온 원문이 선택된 채로 열립니다. 화면 아래의 위키 만들기를 누르면
          개념별 문서가 만들어집니다.
        </p>
        <p v-if="summary?.limit_reached || summary?.counts?.failed" class="key">
          <template v-if="summary.limit_reached">
            상한(파일 100개·합계 20MiB)을 넘은 파일은 가져오지 않았습니다.
          </template>
          <template v-if="summary.counts?.failed">
            파일 {{ summary.counts.failed }}개는 읽지 못해 가져오지 않았습니다.
          </template>
        </p>
        <p v-if="needsKey" class="key">
          위키를 만들려면 LLM API 키가 필요합니다. 원문 화면 왼쪽 아래의 설정에서 먼저 넣어 주세요.
        </p>
        <button
          type="button"
          :class="['btn', summary?.collection_job_id ? 'btn-outline' : 'btn-primary']"
          :disabled="working"
          @click="toSources"
        >
          원문 화면으로
        </button>
      </template>

      <template v-else-if="kind">
        <p class="lead">{{ KINDS[kind].lead }}</p>
        <SourceAddForm
          ref="form"
          :key="kind"
          class="form-step"
          :kind="kind"
          @collected="onCollected"
        />
      </template>

      <template v-else>
        <p class="lead">
          가져온 원문으로 개념별 위키를 만들고, 문장마다 어느 원문에서 왔는지 남깁니다. 다른 종류의
          원문은 나중에 원문 화면에서 더할 수 있습니다.
        </p>
        <ul class="choices" aria-label="가져올 원문">
          <li v-for="(k, id) in KINDS" :key="id">
            <button type="button" class="choice" @click="kind = id">
              <span class="tile"><component :is="k.icon" :size="18" aria-hidden="true" /></span>
              <span class="text">
                <b>{{ k.label }}</b>
                <small>{{ k.desc }}</small>
              </span>
              <ChevronRight :size="16" class="chev" aria-hidden="true" />
            </button>
          </li>
        </ul>
      </template>

      <button
        v-if="!collected"
        type="button"
        class="link later"
        :disabled="working"
        @click="finish('/')"
      >
        나중에 하기
      </button>
    </main>
  </div>
</template>

<style scoped>
/* 부트 화면과 같은 열(아이콘·제목이 왼쪽 선에 맞는다)이되, 폼이 들어가도록 넓고 위로 올린다 */
.welcome {
  height: 100dvh;
  overflow-y: auto;
}
.column {
  display: grid;
  align-content: start;
  justify-items: start;
  gap: 16px;
  width: min(440px, calc(100vw - 48px));
  margin: 0 auto;
  padding: 20vh 0 64px;
}
.back {
  margin: 0 0 -8px -8px;
  color: var(--ink-2);
}
.back:hover {
  color: var(--ink);
}
h1 {
  display: flex;
  align-items: center;
  gap: 8px;
}
.done {
  color: var(--accent);
}
.lead {
  color: var(--ink-2);
  word-break: keep-all;
}
.key {
  justify-self: stretch;
  padding: 8px 12px;
  border-radius: var(--radius);
  background: var(--inset);
  word-break: keep-all;
}
.form-step {
  justify-self: stretch;
}
/* 고르는 단계: 설정 화면처럼 한 묶음 안에 줄을 쌓는다 */
.choices {
  justify-self: stretch;
  margin-top: 8px;
  padding: 0;
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: 8px;
  list-style: none;
}
.choices li + li {
  border-top: 1px solid var(--hairline);
}
.choice {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  padding: 12px;
  border-radius: 0;
  text-align: left;
  transition: background-color 120ms;
}
.choice:hover {
  background: var(--hover);
}
.choice:focus-visible {
  outline-offset: -2px;
}
.tile {
  display: grid;
  flex: none;
  place-items: center;
  width: 36px;
  height: 36px;
  border-radius: 8px;
  color: var(--ink-2);
  background: var(--inset);
  box-shadow: inset 0 0 0 1px var(--hairline);
}
.text {
  display: grid;
  flex: 1;
  gap: 2px;
  min-width: 0;
}
.text b {
  font-weight: 500;
}
.text small {
  color: var(--ink-2);
  font-size: 13px;
  line-height: 18px;
  word-break: keep-all;
}
.chev {
  flex: none;
  color: var(--ink-3);
}
.later {
  margin-top: 16px;
  color: var(--ink-2);
}
</style>
