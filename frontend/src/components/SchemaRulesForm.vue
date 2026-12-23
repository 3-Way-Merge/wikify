<script>
// 마법사 [다음]과 편집 패널 [저장]이 같은 기준을 쓰도록 여기 한곳에 둔다
export const MAX_KEYWORDS = 20;
export const rulesValid = (r) =>
  !!r.classification_criteria.trim() &&
  r.sections.length > 0 &&
  r.focus_keywords.length <= MAX_KEYWORDS;
</script>

<script setup>
// 한 부분만 그릴 때(마법사)는 단계 제목이 같은 말을 보여 주므로 legend는 화면 낭독기에만 남긴다.
// 스키마 rules_json의 정리 방식(how)·요약 강도(depth) 편집. 미리보기는 고정 예시라 서버·LLM을 부르지 않는다.
import { computed, ref, useId } from "vue";
const rules = defineModel({ type: Object, required: true });
defineProps({ part: { type: String, default: undefined } });
// 온보딩 마법사와 스키마 편집 패널이 한 화면에 함께 뜰 수 있어 라디오 name·id를 인스턴스마다 다르게 둔다
const uid = useId();

// 예시 원문을 문장 단위로 나눠 둔다. 미리보기의 [n]은 이 n번째 문장을 가리킨다
const SAMPLE = [
  "하이브리드 검색은 키워드 검색(BM25)과 벡터 검색 결과를 RRF로 합친다.",
  "RRF는 순위마다 1/(60+순위) 점수를 더하므로 점수 척도가 달라도 섞을 수 있다.",
  "다만 임베딩 키가 없으면 키워드 검색만 쓴다.",
  "예를 들어 '연차 신청'을 물으면 BM25는 '연차'가 든 문서를, 벡터 검색은 '휴가 사용 절차' 문서를 찾는다.",
];
const SAMPLE_HEADINGS = ["하이브리드 검색", "RRF 점수", "키워드 폴백"];
const DEPTHS = [
  {
    value: "concise",
    label: "간결히",
    hint: "핵심 한 문장만 남깁니다.",
    text: ["하이브리드 검색은 키워드 검색(BM25)과 벡터 검색 결과를 RRF로 합친다.[1]"],
  },
  {
    value: "balanced",
    label: "균형 있게",
    hint: "핵심과 조건을 몇 문장으로 정리합니다.",
    text: [
      "하이브리드 검색은 키워드 검색(BM25)과 벡터 검색 결과를 RRF로 합친다.[1]",
      "RRF는 순위로 점수를 더하므로 점수 척도가 달라도 두 결과를 섞을 수 있다.[2]",
      "임베딩 키가 없으면 키워드 검색만 쓴다.[3]",
    ],
  },
  {
    value: "detailed",
    label: "자세히",
    hint: "수식·조건·예시까지 남깁니다.",
    text: [
      "하이브리드 검색은 키워드 검색(BM25)과 벡터 검색 결과를 RRF로 합친다.[1]",
      "RRF는 순위마다 1/(60+순위) 점수를 더하므로 점수 척도가 달라도 두 결과를 섞을 수 있다.[2]",
      "다만 임베딩 키가 없으면 벡터 검색 없이 키워드 검색만 쓴다.[3]",
      "예를 들어 '연차 신청'을 물으면 BM25는 '연차'가 든 문서를, 벡터 검색은 '휴가 사용 절차' 문서를 찾는다.[4]",
    ],
  },
  {
    value: "enriched",
    label: "더 자세히 + 보충",
    hint: "자세히보다 더 풀어 쓰고, 원문에 없는 배경 설명은 본문 아래 'AI 보충' 칸에 따로 표시합니다.",
    text: [
      "하이브리드 검색은 키워드 검색(BM25)과 벡터 검색 결과를 RRF로 합친다.[1]",
      "RRF는 순위마다 1/(60+순위) 점수를 더하므로 점수 척도가 달라도 두 결과를 섞을 수 있다.[2]",
      "다만 임베딩 키가 없으면 벡터 검색 없이 키워드 검색만 쓴다.[3]",
      "예를 들어 '연차 신청'을 물으면 BM25는 '연차'가 든 문서를, 벡터 검색은 '휴가 사용 절차' 문서를 찾는다.[4]",
      "(AI 보충 · 원문에 없음) BM25는 단어 빈도와 문서 길이로 점수를 매기는 전통적인 검색 방식이다.",
    ],
  },
];

const split = (text) => [
  ...new Set(
    text
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean)
  ),
];
// 쉼표 입력은 글자 그대로 두고 배열만 갱신한다. 배열에서 다시 합치면 "a,"가 바로 "a"로 줄어 다음 항목을 칠 수 없다
const sectionsText = ref(rules.value.sections.join(", "));
const keywordsText = ref(rules.value.focus_keywords.join(", "));
const keywordCount = computed(() => split(keywordsText.value).length);
function setSections(text) {
  sectionsText.value = text;
  rules.value.sections = split(text);
}
function setKeywords(text) {
  keywordsText.value = text;
  rules.value.focus_keywords = split(text);
}
const headings = computed(() =>
  rules.value.section_mode === "fixed"
    ? rules.value.sections
    : [...new Set([...rules.value.focus_keywords, ...SAMPLE_HEADINGS])]
);
const depth = computed(
  () => DEPTHS.find((d) => d.value === rules.value.summary_depth) ?? DEPTHS[1]
);
</script>

<template>
  <div class="rules">
    <fieldset v-if="part !== 'depth'">
      <legend :class="{ 'sr-only': part }">어떻게 정리할지</legend>
      <label>정리 기준<textarea v-model="rules.classification_criteria" rows="2"></textarea></label>
      <label
        >섹션 (쉼표로 구분)<input :value="sectionsText" @input="setSections($event.target.value)"
      /></label>
      <fieldset>
        <legend>소제목 방식</legend>
        <label class="choice"
          ><input
            v-model="rules.section_mode"
            type="radio"
            :name="`${uid}-section_mode`"
            value="fixed"
          />고정 목차</label
        >
        <label class="choice"
          ><input
            v-model="rules.section_mode"
            type="radio"
            :name="`${uid}-section_mode`"
            value="auto_keywords"
          />키워드로 자동 구성</label
        >
      </fieldset>
      <label
        >핵심 키워드 (쉼표로 구분, 최대 {{ MAX_KEYWORDS }}개)<input
          :value="keywordsText"
          :aria-invalid="keywordCount > MAX_KEYWORDS"
          :aria-describedby="`${uid}-keyword-count`"
          @input="setKeywords($event.target.value)"
      /></label>
      <small :id="`${uid}-keyword-count`" :class="{ 'save-error': keywordCount > MAX_KEYWORDS }">
        {{ keywordCount }}/{{ MAX_KEYWORDS }}개<template v-if="keywordCount > MAX_KEYWORDS">
          · {{ MAX_KEYWORDS }}개 이하로 줄여야 저장할 수 있습니다.</template
        >
      </small>
      <small>소제목 미리보기 (예시 원문 기준)</small>
      <ul class="preview headings" aria-live="polite" aria-label="소제목 미리보기">
        <li v-for="h in headings" :key="h">{{ h }}</li>
      </ul>
    </fieldset>
    <fieldset v-if="part !== 'how'">
      <legend :class="{ 'sr-only': part }">얼마나 요약할지</legend>
      <label v-for="d in DEPTHS" :key="d.value" class="choice card">
        <input
          v-model="rules.summary_depth"
          type="radio"
          :name="`${uid}-summary_depth`"
          :value="d.value"
        />
        <span
          ><strong>{{ d.label }}</strong> <small>{{ d.hint }}</small></span
        >
      </label>
      <small>예시 원문 기준 미리보기 (실제 결과는 원문에 따라 달라집니다)</small>
      <ol class="preview sample" aria-label="예시 원문">
        <li v-for="(s, i) in SAMPLE" :key="i">[{{ i + 1 }}] {{ s }}</li>
      </ol>
      <p class="preview" aria-live="polite">{{ depth.text.join(" ") }}</p>
    </fieldset>
  </div>
</template>

<style scoped>
.rules,
.rules fieldset {
  display: grid;
  gap: 16px;
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}
.choice {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--ink);
  font-size: 14px;
  font-weight: 400;
}
.card {
  padding: 8px 12px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
}
.card:has(:checked) {
  border-color: var(--accent);
}
.preview {
  margin: 0;
  padding: 8px 12px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  color: var(--ink);
  font-size: 14px;
  line-height: 22px;
}
.headings {
  list-style: none;
  font-size: 15px;
  font-weight: 600;
}
.sample {
  padding-left: 12px;
  list-style: none;
  color: var(--ink-2);
  font-size: 13px;
}
</style>
