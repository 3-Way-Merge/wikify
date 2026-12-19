<script setup>
// S02 원문 추가(우측 패널): 텍스트·URL·PDF·Notion 한 건이나 로컬 폴더 하나를 보내고 수집 Job이 끝날 때까지 따라간다.
// 입력 칸의 name이 곧 API 필드명이라 폼 값을 그대로 요청 본문으로 쓴다.
import { computed, onUnmounted, ref } from "vue";
import { LoaderCircle } from "lucide-vue-next";
import { api, errorText, waitForJob } from "@/api/client";
import { invoke, isDesktop } from "@/desktop";
import SourceJobProgress from "@/components/SourceJobProgress.vue";

// kind를 정하면 그 종류만 보이고 종류 탭을 숨긴다 (첫 실행 안내)
const props = defineProps({ kind: { type: String, default: "" } });
// 수집됐거나 이미 있던 원문 행 [{id, title, source_type, collected_at?}]과, 로컬 폴더 수집이면 result_summary
const emit = defineEmits(["collected"]);
const leaving = new AbortController();
onUnmounted(() => leaving.abort());

const TABS = [
  ["notion", "Notion"],
  ["url", "URL"],
  ["pdf", "PDF"],
  ["text", "텍스트"],
  ["local", "로컬 폴더"],
];
const tab = ref(props.kind || "text");
const busy = ref(false);
const job = ref(null);
const error = ref("");
const result = ref("");
// 로컬 폴더 탭: 서버가 허용한 폴더 [{id, name}]. null이면 아직 불러오지 못했다
const folders = ref(null);
const foldersLoading = ref(false);
const folderId = ref("");
// 데스크톱은 고른 폴더 하나를 id "desktop"으로 등록하므로(src-tauri main.rs) 이름 대신 실제 경로를 보인다
const desktopFolder = ref("");
const connecting = ref(false); // 고른 폴더로 로컬 엔진을 다시 시작하는 중
const summary = ref(null); // 로컬 폴더 수집의 result_summary

async function loadFolders() {
  foldersLoading.value = true;
  error.value = "";
  try {
    folders.value = (await api("/sources/local-folders/")).results;
    folderId.value = folders.value[0]?.id ?? "";
    if (isDesktop) {
      desktopFolder.value = await invoke("get_settings").then(
        (s) => s.local_folder,
        () => ""
      );
    }
  } catch (e) {
    error.value = errorText(e);
  } finally {
    foldersLoading.value = false;
  }
}

const preview = ref(null);
const checked = ref([]);
function pick(id) {
  preview.value = null;
  tab.value = id;
  if (id === "local" && !folders.value && !foldersLoading.value) loadFolders();
}
pick(tab.value);

async function pickFolder() {
  error.value = "";
  try {
    const path = await invoke("pick_local_folder");
    if (!path) return;
    connecting.value = true;
    await invoke("start_backend");
    await loadFolders();
  } catch {
    error.value = "폴더를 선택하지 못했습니다.";
  } finally {
    connecting.value = false;
  }
}

function send(data) {
  if (tab.value === "notion") {
    return api("/sources/notion/", {
      method: "POST",
      body: { ...Object.fromEntries(data), selected_page_ids: checked.value },
    });
  }
  if (tab.value === "local") {
    return api("/sources/local/", { method: "POST", body: Object.fromEntries(data) });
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
  if (tab.value === "notion" && !preview.value) {
    busy.value = true;
    job.value = null;
    error.value = "";
    try {
      preview.value = await api("/sources/notion/preview/", {
        method: "POST",
        body: Object.fromEntries(data),
      });
      checked.value = preview.value.pages.map((p) => p.page_id);
    } catch (e) {
      error.value = errorText(e);
    } finally {
      busy.value = false;
    }
    return;
  }
  const tree = preview.value;
  preview.value = null;

  if (form.elements.notion_token) form.elements.notion_token.value = "";
  // Job을 기다리는 사이 탭을 바꿔도 보낸 종류로 결과를 처리한다
  const local = tab.value === "local";
  // 폼은 로컬 문서의 제목(상대 경로)을 모른다. 목록을 다시 불러오면 실제 제목으로 바뀐다
  const row = local
    ? { source_type: "local_file", title: "로컬 문서" }
    : {
        source_type: tab.value,
        title: data.get("title") || data.get("url") || data.get("page_url"),
      };
  busy.value = true;
  job.value = null;
  error.value = "";
  result.value = "";
  summary.value = null;
  try {
    const accepted = await send(data);
    job.value = accepted;
    const done = await waitForJob(accepted.job_id, (j) => (job.value = j), leaving.signal);
    if (done.status === "failed") {
      error.value = done.error_message.replace(/^[A-Z_]+: /, "");
      return;
    }
    const { source_document_ids: ids, versions_created } = done.result_summary;
    if (tree) {
      const pages = done.result_summary.pages;
      const found = pages.map((item) => {
        const p = tree.pages.find((p) => p.page_id === item.page_id);
        return {
          ...row,
          id: item.source_document_id,
          title: p.title,
          path: p.path,
          version: item.source_version_id,
          edited: p.last_edited_time,
        };
      });
      result.value = `원문 ${pages.length}건을 가져왔습니다. 건너뜀 ${done.result_summary.skipped_page_ids.length}건`;
      if (found.length)
        emit("collected", found, {
          collection_job_id: accepted.job_id,
          skipped: done.result_summary.skipped_page_ids.length,
        });
      form.reset();
      return;
    }
    const rows = ids.map((id) => ({ ...row, id, collected_at: done.finished_at }));
    if (local) {
      summary.value = done.result_summary;
      // 신규·변경 문서만 컴파일 후보로 골라 둔다. 하나도 없으면 목록을 건드리지 않는다
      if (ids.length) emit("collected", rows, done.result_summary);
      return;
    }
    result.value = versions_created
      ? `원문 ${ids.length}건을 등록했습니다. 목록에서 선택해 두었습니다.`
      : "바뀐 내용이 없어 새 버전을 만들지 않았습니다.";
    emit("collected", rows);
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

// 수집하거나 엔진을 다시 시작하는 동안. 감싼 화면(첫 실행 안내)이 이동 버튼을 잠그는 데 쓴다
defineExpose({ working: computed(() => busy.value || connecting.value) });
</script>

<template>
  <section aria-label="원문 추가">
    <div v-if="!kind" class="tabs" role="group" aria-label="원문 종류">
      <button
        v-for="[id, label] in TABS"
        :key="id"
        type="button"
        :disabled="busy"
        :aria-pressed="tab === id"
        @click="pick(id)"
      >
        {{ label }}
      </button>
    </div>
    <form class="form" @submit.prevent="submit">
      <fieldset :disabled="busy">
        <template v-if="tab === 'notion'">
          <label>
            페이지 URL 또는 ID
            <input
              @input="preview = null"
              name="page_url"
              required
              placeholder="https://www.notion.so/…"
            />
          </label>
          <label>
            Integration 토큰
            <input
              @input="preview = null"
              name="notion_token"
              type="password"
              autocomplete="off"
              required
            />
            <small>토큰은 미리보기와 수집에만 쓰고 저장하지 않습니다.</small>
          </label>
        </template>
        <template v-else-if="tab === 'local'">
          <div v-if="isDesktop">
            <button
              type="button"
              class="btn btn-outline"
              :disabled="connecting"
              @click="pickFolder"
            >
              <LoaderCircle v-if="connecting" :size="14" class="spin" aria-hidden="true" />
              {{ connecting ? "폴더 연결 중…" : "폴더 선택" }}
            </button>
          </div>
          <p v-if="connecting" class="hint" role="status">
            고른 폴더로 로컬 엔진을 다시 시작하고 있습니다. 몇 초 걸립니다.
          </p>
          <template v-else-if="foldersLoading">
            <p class="sr-only" role="status">폴더 목록을 불러오는 중입니다.</p>
            <div class="folders skeleton" aria-hidden="true">
              <i style="width: 32%"></i>
              <i style="width: 48%"></i>
            </div>
          </template>
          <p v-else-if="folders && !folders.length" class="hint">
            <template v-if="isDesktop"> 폴더 선택을 눌러 수집할 폴더를 고르세요. </template>
            <template v-else>
              로컬 폴더 수집이 꺼져 있습니다. 로컬 실행 환경의 <code>.env</code>에서
              <code>LOCAL_SOURCE_ROOTS</code>를 설정하세요.
            </template>
          </p>
          <fieldset v-else-if="folders" class="folders">
            <legend>워크스페이스</legend>
            <label v-for="f in folders" :key="f.id" class="choice">
              <input v-model="folderId" type="radio" name="folder_id" :value="f.id" required />
              {{ f.id === "desktop" && desktopFolder ? desktopFolder : f.name }}
            </label>
            <small>Markdown(.md) 파일을 수집합니다. 파일은 읽기만 합니다.</small>
          </fieldset>
        </template>
        <template v-else>
          <label>
            <span>제목<template v-if="tab === 'url'"> (선택)</template></span>
            <input name="title" maxlength="500" :required="tab !== 'url'" />
          </label>
          <label v-if="tab === 'text'">
            본문
            <textarea name="text" rows="9" required></textarea>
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
        <template v-if="tab === 'notion'">
          <fieldset v-if="preview" class="folders">
            <legend>가져올 문서 {{ checked.length }} / {{ preview.pages.length }}</legend>
            <label class="choice"
              ><input
                type="checkbox"
                :checked="checked.length === preview.pages.length"
                @change="checked = $event.target.checked ? preview.pages.map((p) => p.page_id) : []"
              />전체 선택</label
            >
            <label
              v-for="p in preview.pages"
              :key="p.page_id"
              class="choice"
              :style="{ marginLeft: p.depth * 12 + 'px' }"
              :title="p.path.join(' / ')"
            >
              <input v-model="checked" type="checkbox" :value="p.page_id" />
              <span
                >{{ p.title }}
                <small
                  >{{ p.already_collected ? "기수집" : "" }}
                  {{
                    p.last_edited_time
                      ? new Date(p.last_edited_time).toLocaleString("ko-KR", {
                          timeZone: "Asia/Seoul",
                        })
                      : ""
                  }}</small
                ></span
              >
            </label>
            <small v-if="preview.limit_reached">최대 50개까지 표시합니다.</small>
          </fieldset>
          <button class="btn btn-primary" type="submit" :disabled="!!preview && !checked.length">
            {{
              busy
                ? job
                  ? "수집 중…"
                  : "조회 중…"
                : preview
                  ? "선택한 문서 가져오기"
                  : "하위 페이지 확인"
            }}
          </button>
        </template>
        <div v-else-if="tab !== 'local'" class="form-actions">
          <button class="btn btn-primary" type="submit">
            {{ busy ? "수집 중…" : "수집 시작" }}
          </button>
        </div>
        <div v-else-if="folders?.length" class="form-actions">
          <button class="btn btn-primary" type="submit">
            {{ busy ? "가져오는 중…" : "가져오기" }}
          </button>
        </div>
      </fieldset>
    </form>
    <div class="result" aria-live="polite">
      <SourceJobProgress v-if="job" label="수집 작업" :status="job.status">
        <p v-if="result" class="notice">{{ result }}</p>
        <template v-if="summary">
          <p class="notice counts">
            <span>신규 {{ summary.counts.created }}</span>
            <span>변경 {{ summary.counts.updated }}</span>
            <span>변경 없음 {{ summary.counts.unchanged }}</span>
            <span>복원 미지원 {{ summary.counts.restored_unsupported }}</span>
            <span>제외 {{ summary.counts.excluded }}</span>
            <span>실패 {{ summary.counts.failed }}</span>
            <span>탐색 {{ summary.counts.scanned }}</span>
          </p>
          <p v-if="summary.counts.restored_unsupported > 0" class="notice">
            기존 수집본이 유지되며, 로컬 파일과 DB의 현재 내용이 다를 수 있습니다.
          </p>
          <p v-if="summary.limit_reached" class="notice">
            상한(파일 100개·합계 20MiB)을 넘은 파일은 가져오지 않았습니다.
          </p>
        </template>
      </SourceJobProgress>
    </div>
    <p v-if="error" class="save-error" role="alert">
      {{ error }}
      <button v-if="tab === 'local' && !folders" type="button" class="link" @click="loadFolders">
        다시 시도
      </button>
    </p>
  </section>
</template>

<style scoped>
/* 288px 패널에 다섯 탭이 한 줄로 들어가게 간격을 줄인다 */
.tabs {
  gap: 12px;
}
.form {
  margin-top: 16px;
}
.folders {
  gap: 8px;
}
.choice {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--ink);
  font-size: 14px;
  font-weight: 400;
  overflow-wrap: anywhere;
}
.result,
.save-error {
  margin-top: 16px;
}
.counts {
  display: flex;
  flex-wrap: wrap;
  gap: 0 12px;
  font-variant-numeric: tabular-nums;
}
code {
  font: 12px var(--mono);
}
</style>
