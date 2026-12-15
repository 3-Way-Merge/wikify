<script setup>
// 데스크톱 설정 모달: LLM 키·모델·임베딩 방식을 OS 키체인에 저장하고 sidecar를 재시작한다.
import { ref } from "vue";
import { invoke } from "@/desktop";

const dialog = ref(null);
const hasKey = ref(false);
// 키는 반응형 상태에 두지 않고 저장할 때 입력 칸에서 바로 읽는다(자동 채움은 input 이벤트가 없을 수 있다)
const keyInput = ref(null);
const llmModel = ref("");
const embeddingBackend = ref("api");
const saving = ref(false);
const error = ref(false);

async function open() {
  error.value = false;
  hasKey.value = false;
  dialog.value.showModal();
  keyInput.value.value = "";
  try {
    const settings = await invoke("get_settings");
    hasKey.value = settings.has_llm_api_key;
    llmModel.value = settings.llm_model;
    embeddingBackend.value = settings.embedding_backend;
  } catch {
    // 읽지 못해도 기본값으로 열어 둔다
  }
}

async function save() {
  saving.value = true;
  error.value = false;
  try {
    await invoke("save_settings", {
      settings: {
        llm_api_key: keyInput.value.value,
        llm_model: llmModel.value,
        embedding_backend: embeddingBackend.value,
      },
    });
    keyInput.value.value = "";
    await invoke("start_backend");
    location.reload();
  } catch {
    error.value = true;
  } finally {
    saving.value = false;
  }
}

defineExpose({ open });
</script>

<template>
  <dialog ref="dialog" class="dialog" aria-labelledby="settings-title">
    <form class="form" @submit.prevent="save">
      <h2 id="settings-title">설정</h2>
      <label>
        LLM API 키
        <input
          ref="keyInput"
          type="password"
          autocomplete="off"
          :placeholder="hasKey ? '저장됨. 바꾸려면 새 키를 입력하세요' : ''"
        />
        <small>키는 OS 키체인에 저장되고 화면에 다시 표시되지 않습니다.</small>
      </label>
      <label>
        LLM 모델 (선택)
        <input v-model="llmModel" type="text" placeholder="비워 두면 기본 모델을 씁니다" />
      </label>
      <label>
        임베딩 방식
        <select v-model="embeddingBackend">
          <option value="api">API 임베딩</option>
          <option value="local">로컬 Qwen3</option>
        </select>
      </label>
      <p v-if="error" class="save-error" role="alert">설정을 저장하지 못했습니다.</p>
      <div class="form-actions">
        <button type="button" class="btn" :disabled="saving" @click="dialog.close()">닫기</button>
        <button class="btn btn-primary" type="submit" :disabled="saving">저장</button>
      </div>
    </form>
  </dialog>
</template>
