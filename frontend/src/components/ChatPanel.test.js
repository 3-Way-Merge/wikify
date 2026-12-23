import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { compileScript, parse } from "@vue/compiler-sfc";
import * as vue from "vue";

// 실제 SFC의 setup을 실행하고 네트워크와 앱 의존성만 바꾼다. DOM·추가 패키지는 필요 없다.
const source = readFileSync(new URL("./ChatPanel.vue", import.meta.url), "utf8");
const { descriptor } = parse(source);
const compiled = compileScript(descriptor, { id: "chat-panel-regression" }).content;
const executable = compiled
  .replace(/^import\s+\{([\s\S]*?)\}\s+from\s+["']([^"']+)["'];?/gm, (_, names, module) => {
    return `const {${names.replace(/\s+as\s+/g, ": ")}} = modules[${JSON.stringify(module)}];`;
  })
  .replace("export default", "return");

function setupPanel() {
  const calls = [];
  const draft = { title: "HDFS", body_md: "## 개요", sources: [] };
  const api = async (path, options) => {
    calls.push({ path, options });
    return path === "/sources/research/" ? { job_id: "job-1" } : draft;
  };
  const component = new Function("modules", executable)({
    vue: { ...vue, onMounted: () => {}, onUnmounted: () => {} },
    "vue-router": { useRouter: () => ({ push: () => {} }) },
    "lucide-vue-next": {},
    "@/api/client": {
      api,
      ApiError: class extends Error {},
      errorText: (err) => err.message,
      waitForJob: async () => ({
        status: "succeeded",
        result_summary: { draft_id: "draft-1" },
      }),
    },
    "@/lib/markdown": { renderMarkdown: () => "" },
    "@/stores/pages": { usePagesStore: () => ({ pages: [] }) },
  });
  const panel = component.setup({}, { expose: () => {}, emit: () => {} });
  return { panel, calls, draft };
}

test("500자 보류 질문은 한 번의 클릭으로 조사한다", () => {
  const { panel, calls } = setupPanel();
  const topic = "가".repeat(500);
  panel.startResearch(topic, true);
  assert.equal(calls.length, 1);
  assert.deepEqual(calls[0].options.body, { topic, use_web_search: true });
  assert.equal(panel.exchanges.value.length, 1);
});

test("501자 보류 질문은 API 호출 없이 조사 입력창에 옮기고 포커스한다", async () => {
  const { panel, calls } = setupPanel();
  const topic = "가".repeat(501);
  let focused = false;
  panel.input.value = { focus: () => (focused = true) };
  panel.startResearch(topic, true);
  await vue.nextTick();
  assert.equal(calls.length, 0);
  assert.equal(panel.exchanges.value.length, 0);
  assert.equal(panel.mode.value, "research");
  assert.equal(panel.question.value, topic);
  assert.equal(panel.useWebSearch.value, true);
  assert.equal(focused, true);
  assert.match(panel.researchLengthMessage.value, /500자 이하.*501자/);
});

test("도구로 켠 조사 모드도 501자 전송을 막고 줄인 입력만 보낸다", () => {
  const { panel, calls } = setupPanel();
  panel.enableResearchMode();
  panel.question.value = "나".repeat(501);
  panel.send();
  assert.equal(calls.length, 0);
  assert.equal(panel.question.value.length, 501);
  assert.equal(panel.researchTooLong.value, true);
  assert.match(panel.researchLengthMessage.value, /501자/);
  panel.question.value = "나".repeat(500);
  panel.send();
  assert.equal(calls.length, 1);
  assert.equal(panel.question.value, "");
  assert.equal(panel.researchLengthMessage.value, "");
});

test("조사 글자 수는 DRF와 같이 코드 포인트로 센다", () => {
  const { panel, calls } = setupPanel();
  panel.enableResearchMode();
  panel.question.value = "😀".repeat(500);
  assert.equal(panel.researchLength.value, 500);
  panel.send();
  assert.equal(calls.length, 1);
});

test("일반 채팅의 501자 질문과 기존 요청 계약을 유지한다", () => {
  const { panel, calls } = setupPanel();
  panel.question.value = "다".repeat(501);
  panel.send();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].path, "/chat/");
  assert.equal(calls[0].options.body.question.length, 501);
  assert.equal(calls[0].options.body.retrieval_mode, "hybrid");
  assert.match(calls[0].options.body.session_id, /^[0-9a-f-]{36}$/);
});

test("Job 완료 후 소유자 전용 경로에서 초안 본문을 받는다", async () => {
  const { panel, calls, draft } = setupPanel();
  const item = { question: "HDFS", useWebSearch: true };
  await panel.runResearch(item);
  assert.deepEqual(
    calls.map((call) => call.path),
    ["/sources/research/", "/sources/research/draft-1/"]
  );
  assert.equal(item.draft.body_md, draft.body_md);
  assert.equal(item.pending, false);
});
