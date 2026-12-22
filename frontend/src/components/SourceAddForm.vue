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
onUnmounted(() => {
  leaving.abort();
  stopDiscovery();
  retryCredentials = null;
});

const TABS = [
  ["notion", "Notion"],
  ["url", "URL"],
  ["pdf", "PDF"],
  ["text", "텍스트"],
  ["local", "로컬 폴더"],
];
const tab = ref(props.kind || "text");
const busy = ref(false);
const collecting = ref(false); // busy 중 가져오기(Job)인지. 아니면 미리보기 조회 중이다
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

// Notion 미리보기. 첫 응답(루트와 바로 아래)을 곧바로 보여 주고, 나머지는 서버가 서명한 next_cursor로
// 뒤에서 이어 찾는다. 찾는 동안에도 고르고 가져올 수 있다. 토큰은 입력 칸 값을 그대로 다시 보낸다.
const preview = ref(null); // { pages }: 지금까지 찾은 페이지(page_id로 합침, 찾은 순서)
const checked = ref([]);
const cursor = ref(null); // 아직 찾을 하위 페이지가 남았으면 이어 찾기 값
const discovering = ref(false);
const paused = ref(null); // { message }: 응답 지연·오류로 멈춤. [이어서 찾기]로 같은 자리부터 다시
const waiting = ref(0); // 요청 한도로 기다리는 초
let waitUntil = 0; // 요청 한도가 풀리는 시각(ms). 가져오기도 이때까지 기다린다
let discoveryRun = 0; // 늘리면 진행 중인 이어 찾기 응답을 버린다(입력 변경·가져오기·화면 이탈)
let credentials = null; // 미리보기에 쓴 { page_url, notion_token }
const retry = ref(null); // { ids, titles }: Notion에서 읽지 못한 페이지(한도·응답 지연·일시 오류)
let retryCredentials = null;
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function stopDiscovery() {
  discoveryRun++;
  discovering.value = false;
  waiting.value = 0;
}

function resetPreview() {
  stopDiscovery();
  preview.value = null;
  cursor.value = null;
  paused.value = null;
  waitUntil = 0;
  credentials = null;
}

// 부모 아래에 자식이 오도록 찾은 순서를 지키며 트리 순서로 펼친다(이어 찾은 페이지는 목록 끝에 도착한다)
const orderedPages = computed(() => {
  const pages = preview.value?.pages ?? [];
  const ids = new Set(pages.map((p) => p.page_id));
  const children = new Map();
  for (const p of pages) {
    const parent = ids.has(p.parent_id) ? p.parent_id : null;
    if (!children.has(parent)) children.set(parent, []);
    children.get(parent).push(p);
  }
  const out = [];
  const stack = [...(children.get(null) ?? [])].reverse();
  while (stack.length) {
    const p = stack.pop();
    out.push(p);
    stack.push(...[...(children.get(p.page_id) ?? [])].reverse());
  }
  return out;
});

function addPages(pages) {
  const list = preview.value.pages;
  const known = new Set(list.map((p) => p.page_id));
  const picked = new Set(checked.value);
  for (const p of pages) {
    if (known.has(p.page_id)) continue;
    known.add(p.page_id);
    list.push(p);
    // 새로 찾은 하위 페이지는 부모를 골라 둔 경우에만 함께 고른다. 사용자가 고른 것은 바꾸지 않는다.
    // 부모가 목록에 없으면(루트이거나 삭제해 숨긴 원문) 루트를 따른다
    const root = list[0]?.parent_id === null ? list[0].page_id : null;
    const from = known.has(p.parent_id) ? p.parent_id : root;
    if (!from || from === p.page_id || picked.has(from)) {
      picked.add(p.page_id);
      checked.value.push(p.page_id);
    }
  }
}

// 미리보기 응답 하나를 반영한다. 계속 찾아도 되면 true
function applyPreview(res) {
  addPages(res.pages);
  cursor.value = res.next_cursor;
  waitUntil = res.stop_reason === "rate_limited" ? Date.now() + res.retry_after * 1000 : 0;
  if (res.stop_reason === "timeout") {
    paused.value = { message: "Notion 응답이 늦어 하위 페이지 찾기를 멈췄습니다." };
    return false;
  }
  return Boolean(cursor.value);
}

async function discover() {
  // 첫 미리보기 응답을 기다리는 사이 화면을 떠났으면 이어 찾지 않는다
  if (leaving.signal.aborted) return;
  const run = ++discoveryRun;
  discovering.value = true;
  paused.value = null;
  try {
    while (cursor.value && run === discoveryRun) {
      const wait = waitUntil - Date.now();
      if (wait > 0) {
        waiting.value = Math.ceil(wait / 1000);
        await sleep(wait);
        if (run !== discoveryRun) return;
        waiting.value = 0;
      }
      let res;
      try {
        res = await api("/sources/notion/preview/", {
          method: "POST",
          body: { ...credentials, cursor: cursor.value },
        });
      } catch (e) {
        if (run === discoveryRun) paused.value = { message: errorText(e) };
        return;
      }
      if (run !== discoveryRun || !applyPreview(res)) return;
    }
  } finally {
    if (run === discoveryRun) discovering.value = false;
  }
}

function pick(id) {
  resetPreview();
  retry.value = null;
  retryCredentials = null;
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

function send(data, selected) {
  if (tab.value === "notion") {
    return api("/sources/notion/", {
      method: "POST",
      body: { ...Object.fromEntries(data), selected_page_ids: selected },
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

// 고른 Notion 페이지를 가져온다. Notion에서 읽지 못한 페이지는 그것만 다시 보낼 수 있게 남긴다
async function collectNotion(body, selected, pages, row, incomplete) {
  const accepted = await api("/sources/notion/", {
    method: "POST",
    body: { ...body, selected_page_ids: selected },
  });
  job.value = accepted;
  const done = await waitForJob(accepted.job_id, (j) => (job.value = j), leaving.signal);
  const byId = new Map(pages.map((p) => [p.page_id, p]));
  const keepForRetry = (ids) => {
    retry.value = { ids, titles: ids.map((id) => byId.get(id)?.title ?? id), pages, row };
    retryCredentials = body;
  };
  if (done.status === "failed") {
    error.value = done.error_message.replace(/^[A-Z_]+: /, "");
    if (done.error_message.startsWith("NOTION_UPSTREAM_ERROR")) keepForRetry(selected);
    return false;
  }
  const { pages: saved, skipped_page_ids: skipped, failed_page_ids: failed } = done.result_summary;
  const found = saved.map((item) => {
    const p = byId.get(item.page_id);
    return {
      ...row,
      id: item.source_document_id,
      title: p?.title ?? row.title,
      path: p?.path ?? [],
      version: item.source_version_id,
      edited: p?.last_edited_time,
    };
  });
  result.value = `원문 ${saved.length}건을 가져왔습니다. 건너뜀 ${skipped.length}건`;
  if (failed?.length) {
    result.value += `, 실패 ${failed.length}건`;
    keepForRetry(failed);
  }
  if (incomplete)
    result.value +=
      ". 하위 페이지를 다 찾기 전에 가져왔습니다. 나머지는 하위 페이지를 다시 확인해 고를 수 있습니다";
  if (found.length)
    emit("collected", found, { collection_job_id: accepted.job_id, skipped: skipped.length });
  return true;
}

async function retryFailed() {
  const saved = retry.value;
  const body = retryCredentials;
  retry.value = null;
  retryCredentials = null;
  busy.value = true;
  collecting.value = true;
  job.value = null;
  error.value = "";
  result.value = "";
  try {
    await collectNotion(body, saved.ids, saved.pages, saved.row, false);
  } catch (e) {
    error.value = errorText(e);
    // 시작하지 못했으면(앞 Job이 받은 요청 한도가 아직 남음 등) 같은 버튼으로 다시 보낼 수 있게 둔다
    if (!job.value && !leaving.signal.aborted) {
      retry.value = saved;
      retryCredentials = body;
    }
  } finally {
    busy.value = false;
    collecting.value = false;
  }
}

async function submit(event) {
  const form = event.target;
  const data = new FormData(form);
  if (tab.value === "notion" && !preview.value) {
    busy.value = true;
    job.value = null;
    error.value = "";
    result.value = "";
    retry.value = null;
    retryCredentials = null;
    credentials = Object.fromEntries(data);
    let first;
    try {
      first = await api("/sources/notion/preview/", { method: "POST", body: credentials });
    } catch (e) {
      error.value = errorText(e);
      credentials = null;
      return;
    } finally {
      busy.value = false;
    }
    preview.value = { pages: [] };
    checked.value = [];
    if (applyPreview(first)) discover();
    return;
  }
  const tree = preview.value;
  // 아직 찾지 못한 하위 페이지가 남았는지. 가져온 뒤에도 알린다
  const incomplete = Boolean(tree && cursor.value);
  const selected = [...checked.value];
  const wait = waitUntil - Date.now();
  // 가져오기를 시작하지 못하면(요청 한도 등) 찾은 목록·체크·이어 찾을 자리·토큰을 되돌린다
  const saved = tree && {
    cursor: cursor.value,
    credentials,
    token: form.elements.notion_token.value,
  };
  resetPreview();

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
  collecting.value = true;
  job.value = null;
  error.value = "";
  result.value = "";
  summary.value = null;
  retry.value = null;
  retryCredentials = null;
  try {
    if (tree && wait > 0) {
      // 미리보기가 받은 요청 한도가 풀릴 때까지 기다렸다 보낸다. 바로 보내면 한도 오류가 난다
      result.value = `Notion 요청 한도 때문에 ${Math.ceil(wait / 1000)}초 뒤 가져오기를 시작합니다.`;
      await sleep(wait);
      if (leaving.signal.aborted) return;
      result.value = "";
    }
    if (tree) {
      const body = Object.fromEntries(data);
      if (await collectNotion(body, selected, tree.pages, row, incomplete)) form.reset();
      return;
    }
    const accepted = await send(data);
    job.value = accepted;
    const done = await waitForJob(accepted.job_id, (j) => (job.value = j), leaving.signal);
    if (done.status === "failed") {
      error.value = done.error_message.replace(/^[A-Z_]+: /, "");
      return;
    }
    const { source_document_ids: ids, versions_created } = done.result_summary;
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
    if (saved && !job.value && !leaving.signal.aborted) {
      preview.value = tree;
      checked.value = selected;
      cursor.value = saved.cursor;
      credentials = saved.credentials;
      form.elements.notion_token.value = saved.token;
    }
  } finally {
    busy.value = false;
    collecting.value = false;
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
              name="page_url"
              required
              placeholder="https://www.notion.so/…"
              @input="resetPreview"
            />
          </label>
          <label>
            Integration 토큰
            <input
              name="notion_token"
              type="password"
              autocomplete="off"
              required
              @input="resetPreview"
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
            <p v-if="cursor" class="hint discovery" role="status">
              <template v-if="waiting">
                Notion 요청 한도 때문에 잠시 멈췄습니다. {{ waiting }}초 뒤 이어서 찾습니다.
              </template>
              <template v-else-if="discovering">
                <LoaderCircle :size="14" class="spin" aria-hidden="true" />
                하위 페이지를 더 찾는 중입니다. 지금 골라 가져와도 됩니다.
              </template>
              <template v-else>
                {{ paused?.message }} 아직 찾지 못한 하위 페이지가 있습니다.
                <button type="button" class="link" @click="discover">이어서 찾기</button>
              </template>
            </p>
            <label class="choice"
              ><input
                type="checkbox"
                :checked="checked.length === preview.pages.length"
                @change="checked = $event.target.checked ? preview.pages.map((p) => p.page_id) : []"
              />전체 선택</label
            >
            <label
              v-for="p in orderedPages"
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
          </fieldset>
          <button class="btn btn-primary" type="submit" :disabled="!!preview && !checked.length">
            {{
              busy
                ? collecting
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
      <p v-if="retry" class="notice">
        {{ retry.ids.length }}건은 Notion에서 읽지 못했습니다(요청 한도·응답 지연·일시 오류):
        {{ retry.titles.join(", ") }}
        <button type="button" class="link" :disabled="busy" @click="retryFailed">
          이 페이지만 다시 가져오기
        </button>
      </p>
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
.discovery {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 8px;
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
