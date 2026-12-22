<script setup>
import { computed, ref, toRaw } from "vue";
import { applyPreferences, chord, invoke, mac, ONBOARDED_KEY } from "@/desktop";
import { api, waitForJob } from "@/api/client";
import LogViewerPanel from "@/components/LogViewerPanel.vue";

const dialog = ref(null),
  keyInput = ref(null),
  prefs = ref(null),
  error = ref(""),
  busy = ref(false),
  keep = ref(true),
  resetting = ref(false);
let original, defaults;
const actions = { search: "검색", settings: "설정", edit: "현재 위키 편집" };
// 화면에서 바로 바뀌는 설정. 나머지는 엔진이 켜질 때만 읽으므로 바뀌면 다시 켠다
const SCREEN_ONLY = ["theme", "shortcuts"];
const conflict = computed(
  () => prefs.value && new Set(Object.values(prefs.value.shortcuts)).size !== 3
);
const reindexNeeded = ref(false);
async function open() {
  if (busy.value) return;
  error.value = "";
  prefs.value = null;
  resetting.value = false;
  keep.value = true;
  dialog.value.showModal();
  try {
    const {
      defaults: base,
      has_llm_api_key,
      has_notion_api_key,
      ...current
    } = await invoke("get_settings");
    defaults = base;
    original = current;
    prefs.value = structuredClone(current);
    hasKey.value = has_llm_api_key;
    hasNotion.value = keepNotion.value = has_notion_api_key;
  } catch {
    error.value = "설정을 읽지 못했습니다. 기존 값은 유지됩니다.";
  }
}
const hasKey = ref(false);
const hasNotion = ref(false),
  keepNotion = ref(false);
function advanced() {
  const { theme, auto_dreaming, dreaming_time, topic_folder } = prefs.value;
  prefs.value = {
    ...structuredClone(defaults),
    theme,
    auto_dreaming,
    dreaming_time,
    topic_folder,
  };
}
// 원문 추가의 폴더 선택처럼 고르면 셸이 바로 저장하므로 엔진도 바로 다시 켠다
async function pickTopicFolder() {
  busy.value = true;
  error.value = "";
  try {
    if ((await api("/jobs/active/")).active) {
      error.value = "진행 중인 작업이 끝나면 폴더를 고르세요.";
      return;
    }
    const path = await invoke("pick_topic_folder");
    if (!path) return;
    original.topic_folder = prefs.value.topic_folder = path;
    await invoke("start_backend");
  } catch {
    error.value = "폴더를 바꾸지 못했습니다. 설정을 다시 열어 확인하세요.";
  } finally {
    busy.value = false;
  }
}
function resetAll() {
  prefs.value = structuredClone(defaults);
  keyInput.value.value = "";
  resetting.value = true;
}
function capture(e, name) {
  const combo = chord(e);
  if (combo) {
    e.preventDefault();
    prefs.value.shortcuts[name] = combo;
  }
}
async function save() {
  if (conflict.value || busy.value) return;
  const wipe = resetting.value;
  const clear = wipe && !keep.value;
  busy.value = true;
  error.value = "";
  const key = keyInput.value.value;
  const forgetNotion = hasNotion.value && !keepNotion.value;
  const embeddingChanged = original.embedding_backend !== prefs.value.embedding_backend;
  const restart =
    key ||
    wipe ||
    forgetNotion ||
    Object.keys(original).some((k) => !SCREEN_ONLY.includes(k) && original[k] !== prefs.value[k]);
  try {
    if (restart && (await api("/jobs/active/")).active) {
      error.value = "진행 중인 작업이 끝나면 저장하세요.";
      return;
    }
    // 전체 초기화는 엔진을 멈추므로 save_settings를 마지막에 부른다
    if (forgetNotion) await invoke("save_notion_token", { token: "" });
    await invoke("save_settings", {
      settings: { ...prefs.value, llm_api_key: key, clear_key: clear, reset_data: wipe },
    });
    if (wipe) {
      // 엔진이 멈춘 상태다. 첫 화면을 새로 읽으면 부트 화면이 빈 DB로 엔진을 켜고 옛 목록과 지워진 문서 주소도 사라진다.
      localStorage.removeItem(ONBOARDED_KEY);
      return location.assign("/");
    }
    keyInput.value.value = "";
    applyPreferences(prefs.value);
    if (restart) {
      await invoke("start_backend");
      if (embeddingChanged || key) reindexNeeded.value = true;
    }
    if (reindexNeeded.value) {
      original = structuredClone(toRaw(prefs.value));
      hasKey.value = hasKey.value || !!key;
      hasNotion.value = keepNotion.value;
    } else dialog.value.close();
  } catch {
    error.value = "설정 저장 또는 엔진 시작에 실패했습니다. 설정을 다시 열어 확인하세요.";
  } finally {
    busy.value = false;
  }
}
async function reindex() {
  busy.value = true;
  error.value = "";
  try {
    const job = await api("/wiki/reindex/", { method: "POST" });
    const done = await waitForJob(job.job_id);
    if (done.status !== "succeeded") throw Error("재색인 실패");
    const { failed, reindexed } = done.result_summary;
    reindexNeeded.value = !!failed.length;
    error.value = "재색인 " + reindexed + "건, 실패 " + failed.length + "건";
  } catch {
    error.value = "재색인에 실패했습니다. 다시 실행하세요.";
  } finally {
    busy.value = false;
  }
}
// 문제 해결 로그는 설정 읽기와 상관없이 보이도록 설정 칸 밖에 둔다(키체인을 못 읽어도 열린다).
// 펼칠 때 패널을 올려 그때의 로그를 읽는다.
const logsOpen = ref(false);
defineExpose({ open });
</script>
<template>
  <dialog
    ref="dialog"
    class="dialog"
    aria-labelledby="settings-title"
    @cancel="busy && $event.preventDefault()"
    @close="!dialog.open && ((prefs = null), (logsOpen = false))"
  >
    <form class="form" @submit.prevent="save">
      <h2 id="settings-title">설정</h2>
      <fieldset v-if="prefs" :disabled="busy" class="form">
        <legend>기본</legend>
        <label
          >LLM API 키<input
            ref="keyInput"
            type="password"
            :disabled="resetting && !keep"
            autocomplete="off"
            :placeholder="hasKey ? '저장됨 · 변경할 때만 입력' : ''"
        /></label>
        <div>
          <label
            >테마<select v-model="prefs.theme">
              <option value="system">시스템</option>
              <option value="light">라이트</option>
              <option value="dark">다크</option>
            </select></label
          ><button
            type="button"
            class="btn"
            aria-label="테마 복원"
            @click="prefs.theme = defaults.theme"
          >
            ↺
          </button>
        </div>
        <button
          type="button"
          class="btn"
          @click="
            prefs.theme = defaults.theme;
            keyInput.value = '';
          "
        >
          기본 섹션 복원
        </button>
        <details>
          <summary>자동 실행</summary>
          <label class="check"
            ><input v-model="prefs.auto_dreaming" type="checkbox" />매일 토픽을 수집하고 새 원문을
            위키에 반영 (LLM 사용)</label
          >
          <label
            >실행 시각 (한국 시간)<input
              v-model="prefs.dreaming_time"
              type="time"
              :disabled="!prefs.auto_dreaming"
          /></label>
          <small
            >앱이 켜져 있을 때만 실행하고, 놓친 실행은 다음에 켤 때 한 번 합니다. 처음에는 아직
            반영하지 않은 원문을 모두 읽습니다(로컬 Markdown은 위키로 만든 것만). 비용은 저장한 LLM
            키로 나갑니다.</small
          >
          <div>
            <label
              >토픽 .md 폴더<small>{{
                prefs.topic_folder || "앱 데이터 폴더의 topics"
              }}</small></label
            ><button type="button" class="btn" @click="pickTopicFolder">폴더 선택</button
            ><button
              type="button"
              class="btn"
              aria-label="토픽 폴더 복원"
              @click="prefs.topic_folder = defaults.topic_folder"
            >
              ↺
            </button>
          </div>
          <small
            >바꾸면 다음 토픽 수집 때 새 폴더에 전부 다시 씁니다. 이전 폴더의 파일은 그대로
            남습니다.</small
          >
          <label v-if="hasNotion" class="check"
            ><input v-model="keepNotion" type="checkbox" />Notion 토큰 보관 (끄고 저장하면
            지움)</label
          >
          <small v-else
            >Notion 페이지도 매일 다시 확인하려면 원문 추가에서 토큰 보관을 켜세요.</small
          >
        </details>
        <details>
          <summary>고급</summary>
          <div>
            <label>LLM 모델<input v-model.trim="prefs.llm_model" placeholder="자동" /></label
            ><button
              class="btn"
              type="button"
              aria-label="모델 복원"
              @click="prefs.llm_model = defaults.llm_model"
            >
              ↺
            </button>
          </div>
          <div>
            <label
              >임베딩<select v-model="prefs.embedding_backend">
                <option value="api">API</option>
                <option value="local">로컬 Qwen3</option>
              </select></label
            ><button
              class="btn"
              type="button"
              aria-label="임베딩 복원"
              @click="prefs.embedding_backend = defaults.embedding_backend"
            >
              ↺
            </button>
          </div>
          <div>
            <label
              >Markdown 폴더<small>{{
                prefs.local_folder || "미지정 · 원문 추가에서 선택"
              }}</small></label
            ><button
              class="btn"
              type="button"
              aria-label="폴더 복원"
              @click="prefs.local_folder = defaults.local_folder"
            >
              ↺
            </button>
          </div>
          <small>단축키 칸을 선택하고 {{ mac ? "⌘" : "Ctrl" }}와 영문·숫자·쉼표를 누르세요.</small>
          <div v-for="(label, name) in actions" :key="name">
            <label
              >{{ label
              }}<input
                readonly
                :value="prefs.shortcuts[name].replace('Mod+', mac ? '⌘' : 'Ctrl+')"
                @keydown="capture($event, name)" /></label
            ><button
              type="button"
              class="btn"
              :aria-label="label + ' 복원'"
              @click="prefs.shortcuts[name] = defaults.shortcuts[name]"
            >
              ↺
            </button>
          </div>
          <button type="button" class="btn" @click="advanced">고급 섹션 복원</button>
          <button type="button" class="btn" @click="reindex">지금 바로 재색인</button>
        </details>
        <button v-if="reindexNeeded" class="btn btn-outline" type="button" @click="reindex">
          임베딩 설정이 변경되었습니다 · 지금 바로 재색인
        </button>
        <button type="button" class="btn" @click="resetAll">전체 초기화</button>
        <label v-if="resetting"><input v-model="keep" type="checkbox" />저장된 키 유지</label>
        <p v-if="resetting" role="alert">
          저장하면 수집한 원문과 위키 문서, 앱 데이터 폴더의 토픽 .md 파일을 모두 삭제합니다. 직접
          고른 폴더의 파일은 지우지 않습니다.{{
            keep ? "" : " 키체인에 저장된 LLM·Notion 키도 지웁니다."
          }}
        </p>
      </fieldset>
      <details :open="logsOpen" @toggle="logsOpen = $event.target.open">
        <summary>문제 해결 로그</summary>
        <LogViewerPanel v-if="logsOpen" />
      </details>
      <p v-if="conflict" role="alert">단축키가 중복됩니다.</p>
      <p v-if="error || busy" role="status">{{ busy ? "처리 중…" : error }}</p>
      <div class="form-actions">
        <button type="button" class="btn" :disabled="busy" @click="dialog.close()">닫기</button
        ><button class="btn btn-primary" :disabled="!prefs || busy || conflict">
          {{ resetting ? "모두 삭제하고 저장" : "저장" }}
        </button>
      </div>
    </form>
  </dialog>
</template>
<style scoped>
fieldset {
  border: none;
  padding: 0;
  min-width: 0;
}
fieldset div {
  display: flex;
  align-items: end;
  gap: 8px;
  margin-block: 8px;
}
label {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}
summary {
  cursor: pointer;
}
details > small {
  display: block;
}
.check {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-block: 8px;
}
dialog {
  max-height: 90vh;
  overflow: auto;
}
</style>
