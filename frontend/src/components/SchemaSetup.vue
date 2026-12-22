<script setup>
import { computed, nextTick, reactive, ref, watch } from "vue";
import { api, waitForJob } from "@/api/client";
import SourceJobProgress from "@/components/SourceJobProgress.vue";
import SchemaRulesForm, { rulesValid } from "@/components/SchemaRulesForm.vue";
const props = defineProps({
  rows: { type: Array, required: true },
  summary: { type: Object, required: true },
});
const emit = defineEmits(["compiled"]);
const busy = ref(false),
  error = ref(""),
  mode = ref(""),
  paths = ref([]),
  step = ref(1),
  heading = ref(null);
// 단계를 오가도 입력이 남도록 rules_json 하나를 세 단계가 함께 쓴다
const rules = reactive({
  classification_criteria: "",
  sections: ["개요", "핵심 내용"],
  summary_depth: "balanced",
  section_mode: "fixed",
  focus_keywords: [],
});
watch(step, () => nextTick(() => heading.value?.focus()));
const progress = ref(null);
const topic = ref(null),
  attempted = ref(false);
const names = computed(() =>
  paths.value.map((p) =>
    p
      .split("/")
      .map((s) => s.trim())
      .join(" / ")
  )
);
const pathsValid = computed(
  () =>
    names.value.length &&
    names.value.every((n) => n.split(" / ").every(Boolean)) &&
    new Set(names.value).size === names.value.length
);
const stepValid = computed(() => (step.value === 1 ? pathsValid.value : rulesValid(rules)));
// 경로 편집은 같은 부모 아래의 하위 분류에도 반영한다.
function rename(index, value) {
  const old = names.value[index];
  const next = value
    .split("/")
    .map((s) => s.trim())
    .join(" / ");
  paths.value = paths.value.map((p, i) => {
    if (i === index) return value;
    return old && names.value[i].startsWith(old + " / ")
      ? next + names.value[i].slice(old.length)
      : p;
  });
}
async function run(path, body) {
  progress.value = await api(path, { method: "POST", body });
  const result = await waitForJob(progress.value.job_id, (j) => (progress.value = j)).catch((e) => {
    progress.value = null;
    throw e;
  });
  if (result.status === "failed") throw Error(result.error_message.replace(/^[A-Z_]+: /, ""));
  return result.result_summary;
}
async function choose(kind) {
  if (mode.value === kind) return;
  mode.value = kind;
  error.value = "";
  progress.value = null;
  if (kind === "date") {
    rules.classification_criteria =
      "기록에 명시된 날짜를 우선하고 없으면 다음 수정일을 사용해 연월별로 정리한다. " +
      props.rows.map((r) => r.title + " — " + date(r)).join(", ");
    paths.value = [...new Set(props.rows.map((r) => date(r).slice(0, 7).replace("-", " / ")))];
    return;
  }
  if (!attempted.value) {
    attempted.value = true;
    busy.value = true;
    try {
      paths.value = [];
      const data = await run("/schemas/recommend/", {
        collection_job_id: props.summary.collection_job_id,
        documents: props.rows.map((r) => ({ source_document_id: r.id, path: r.path })),
      });
      topic.value = data.rules_json;
    } catch (e) {
      error.value = e.message + " 직접 분류를 입력하거나 날짜형을 선택하세요.";
    } finally {
      busy.value = false;
    }
  }
  rules.classification_criteria = topic.value?.classification_criteria || "주제별로 정리한다.";
  paths.value = topic.value?.categories.map((c) => c.name) || [""];
}
function date(r) {
  const found = r.title.match(/\d{4}[-./]\d{1,2}[-./]\d{1,2}/)?.[0];
  if (found)
    return found
      .split(/[-./]/)
      .map((v) => v.padStart(2, "0"))
      .join("-");
  return r.edited
    ? new Date(r.edited).toLocaleDateString("sv-SE", { timeZone: "Asia/Seoul" })
    : "날짜 미상";
}
async function compile() {
  busy.value = true;
  error.value = "";
  try {
    const schema = await api("/schemas/", {
      method: "POST",
      body: {
        // 가져오기마다 분류가 달라 이름을 구분한다. 같은 이름의 새 revision은 편집본으로 쓰인다(Compaction)
        // shortcut: 같은 분에 같은 방식으로 다시 만들면 편집본으로 이어진다, 문제가 되면 초까지 넣는다
        name: `${mode.value === "date" ? "날짜형" : "주제형"} · ${new Date()
          .toLocaleString("sv-SE", { timeZone: "Asia/Seoul" })
          .slice(5, 16)
          .replace("-", "/")}`,
        mode: "preset",
        rules_json: { ...rules, categories: names.value.map((name) => ({ name })) },
      },
    });
    const result = await run("/wiki/compile/", {
      source_document_ids: props.rows.map((r) => r.id),
      source_version_ids: props.rows.map((r) => r.version),
      schema_id: schema.id,
    });
    if (result.failed_pages.length) {
      const saved = result.pages_created + result.pages_updated;
      error.value = `직접 편집했거나 출처 확인에 실패한 문서 ${result.failed_pages.length}개는 바꾸지 않았습니다.${saved ? " 나머지는 위키에 저장했습니다." : ""}`;
      return;
    }
    emit("compiled");
  } catch (e) {
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}
defineExpose({ busy });
</script>
<template>
  <fieldset class="form" :disabled="busy">
    <legend>가져온 문서 {{ rows.length }}개 정리하기</legend>
    <p v-if="summary.skipped">
      숨긴 원문이거나 접근 권한 또는 본문이 없는 페이지 {{ summary.skipped }}개를 건너뛰었습니다.
    </p>
    <p v-if="summary.failed?.length">
      Notion에서 읽지 못한 페이지 {{ summary.failed.length }}개는 가져오지 않았습니다:
      {{ summary.failed.join(", ") }}
    </p>
    <p v-if="summary.incomplete">
      하위 페이지를 다 찾기 전에 가져왔습니다. 나머지는 하위 페이지를 다시 확인해 고를 수 있습니다.
    </p>
    <h2 ref="heading" class="step" tabindex="-1">
      {{ step }}/3 {{ ["분류 방식", "어떻게 정리할지", "얼마나 요약할지"][step - 1] }}
    </h2>
    <template v-if="step === 1">
      <small
        >주제형을 선택하면 제목·첫 문단·페이지 경로를 한 번 전송합니다. 컴파일 시 선택한 문서 본문이
        모델에 전달됩니다.</small
      >
      <div class="form-actions">
        <button
          v-for="[key, name] in [
            ['date', '날짜형'],
            ['topic', '주제형 추천'],
          ]"
          :key="key"
          class="btn btn-outline"
          :aria-pressed="mode === key"
          @click="choose(key)"
        >
          {{ name }}
        </button>
      </div>
      <template v-if="mode && paths.length">
        <small>분류 경로를 / 로 나눠 수정하세요.</small>
        <div
          v-for="(p, i) in paths"
          :key="i"
          class="path"
          :style="{ paddingLeft: Math.min(4, p.split('/').length - 1) * 10 + 'px' }"
        >
          <span v-if="p.includes('/')" aria-hidden="true">└</span>
          <input
            :value="p"
            :aria-label="'분류 경로 ' + (i + 1)"
            @input="rename(i, $event.target.value)"
          />
          <button class="btn" @click="paths.splice(i + 1, 0, p + ' / ')">하위 추가</button>
          <button class="btn" :disabled="paths.length === 1" @click="paths.splice(i, 1)">
            삭제
          </button>
        </div>
        <button class="btn" @click="paths.push('')">+ 분류 추가</button>
        <small v-if="!pathsValid">빈 항목이나 중복된 경로를 확인하세요.</small>
      </template>
    </template>
    <SchemaRulesForm v-else-if="step === 2" v-model="rules" part="how" />
    <SchemaRulesForm v-else v-model="rules" part="depth" />
    <div class="form-actions">
      <button v-if="step > 1" type="button" class="btn" @click="step--">이전</button>
      <button
        v-if="step < 3"
        type="button"
        class="btn btn-primary"
        :disabled="!mode || !stepValid"
        @click="step++"
      >
        다음
      </button>
      <button v-else type="button" class="btn btn-primary" @click="compile">
        확인하고 위키 만들기
      </button>
    </div>
    <SourceJobProgress
      v-if="progress && progress.status !== 'succeeded'"
      label="정리 작업"
      :status="progress.status"
    />
    <p v-if="error" role="alert">{{ error }}</p>
  </fieldset>
</template>
<style scoped>
fieldset {
  margin-block: 20px;
  /* 단계마다 내용 폭이 달라 카드 폭이 흔들리지 않게 칸을 채운다 */
  width: 100%;
  box-sizing: border-box;
  min-width: 0;
  border: 1px solid var(--line);
  padding: 16px;
  border-radius: var(--radius);
}
.step {
  font-size: 14px;
  font-weight: 600;
}
.path {
  display: flex;
  align-items: center;
}
.path input {
  flex: 1;
  min-width: 0;
}
</style>
