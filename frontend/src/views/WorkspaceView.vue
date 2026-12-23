<script>
import { ref } from "vue";
// 문서나 화면을 옮겨도 이어지는 작업 표시. 화면마다 새로 그려지므로 모듈에 둔다
const dreaming = ref(false);
const compacting = ref(false);
</script>

<script setup>
// S03 위키 워크스페이스: 사이드바 문서 목록·목차, 가운데 본문(브리핑·직접 편집), 필요할 때 여는 우측 출처·Chat 패널
import {
  computed,
  defineAsyncComponent,
  nextTick,
  onBeforeUnmount,
  onMounted,
  reactive,
  watch,
} from "vue";
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from "vue-router";
import { invoke, isDesktop } from "@/desktop";
import { Ellipsis, LoaderCircle } from "lucide-vue-next";
import { api, ApiError, errorText, waitForJob } from "@/api/client";
import { renderWiki } from "@/lib/markdown";
import { usePagesStore } from "@/stores/pages";
import AppShell from "@/components/AppShell.vue";
import BriefingCard from "@/components/BriefingCard.vue";
import CitationInspector from "@/components/CitationInspector.vue";
import LibraryNav from "@/components/LibraryNav.vue";
import WikiReader from "@/components/WikiReader.vue";

// CodeMirror는 편집할 때만 받는다
const WikiEditor = defineAsyncComponent(() => import("@/components/WikiEditor.vue"));

const route = useRoute();
const router = useRouter();
const pages = usePagesStore();

const page = ref(null); // GET /api/wiki/pages/{id}/ 응답
const problem = ref(""); // page가 없을 때의 이유: "" (불러오는 중) | missing | empty | error
const errorMessage = ref("");
const bodies = reactive({}); // {slug: body_md}. 좌측 본문 검색용
const selected = ref(null); // 출처 노트에서 고른 인용 번호 n (문장 s{n})
const tab = ref("sources");
// 우측 패널은 닫힌 채로 시작한다. 본문의 [n]이나 상단 바의 출처·Chat으로 연다
const panelOpen = ref(false);
const preview = ref(false); // 편집 중 미리보기 (WikiEditor가 열릴 때마다 끈다)
const scroller = ref(null); // 본문 스크롤 영역 (창 전체는 스크롤하지 않는다)
const doc = computed(() => renderWiki(page.value?.version.body_md, pages.bySlug));
let pendingSection = null; // 챗봇 인용으로 열 때 스크롤할 소제목

// 문서 목록은 들어올 때마다 새로 받는다 (다른 화면에서 제안을 처리했을 수 있다)
const listReady = pages.load().catch(() => {});
// 다른 화면으로 떠나는 중에도 route는 바뀌므로, 이 화면의 경로일 때만 slug로 본다
const currentSlug = () => (route.name === "wiki" ? route.params.slug || "" : null);
const go = (slug) => router.push({ name: "wiki", params: { slug } });
const slugOf = (id) => pages.pages.find((p) => p.id === id)?.slug;

async function open(slug) {
  if (!page.value) problem.value = "";
  try {
    await listReady;
    if (!pages.loaded) await pages.load();
    if (currentSlug() !== slug) return;
    if (!slug) {
      const first = pages.pages[0];
      if (first) router.replace({ name: "wiki", params: { slug: first.slug } });
      else problem.value = "empty";
      return;
    }
    const meta = pages.bySlug[slug];
    if (!meta) {
      page.value = null;
      problem.value = "missing";
      return;
    }
    const data = await api(`/wiki/pages/${meta.id}/`);
    if (currentSlug() !== slug) return; // 기다리는 사이 다른 문서로 옮겼다
    if (editing.value) {
      pendingReloadAfterEdit = true;
      return;
    }
    show(data);
    const first = data.version.sentences[0];
    selected.value = first ? Number(first.sentence_id.slice(1)) : null;
    nextTick(scrollToSection);
  } catch (e) {
    if (currentSlug() !== slug) return;
    page.value = null;
    problem.value = "error";
    errorMessage.value = errorText(e);
  }
}
watch(currentSlug, (slug) => slug !== null && open(slug), { immediate: true });

function show(data) {
  page.value = data;
  bodies[data.slug] = data.version.body_md;
  problem.value = "";
  pendingReloadAfterEdit = false;
}

function scrollToSection() {
  const title = pendingSection;
  pendingSection = null;
  const heading = title && doc.value.headings.find((h) => h.raw === title || h.text === title);
  const el = heading && document.getElementById(heading.id);
  if (!el) return scroller.value?.scrollTo(0, 0);
  el.scrollIntoView({ block: "start" });
  el.focus({ preventScroll: true });
}

function onCite(n) {
  selected.value = n;
  tab.value = "sources";
  panelOpen.value = true;
}

function togglePanel(name) {
  panelOpen.value = !(panelOpen.value && tab.value === name);
  tab.value = name;
}

function openPage(id) {
  const slug = slugOf(id);
  if (slug) go(slug);
}

// 챗봇 답변의 [n]: 그 문서를 열고 section_title과 같은 소제목으로 내려간다
function onChatCitation({ wiki_page_id, section_title }) {
  const slug = slugOf(wiki_page_id);
  if (!slug) return;
  pendingSection = section_title;
  if (slug === page.value?.slug) scrollToSection();
  else go(slug);
}

// FR-11 직접 편집
const editing = ref(false);
const editBaseVersion = ref(null);
const editBaseBody = ref("");
const draft = ref("");
const editorKey = ref(0);
const saving = ref(false);
const conflict = ref(null); // 409 VERSION_CONFLICT의 detail
const saveError = ref("");
const notice = ref("");
const noticeProposalLink = ref(false);
let pendingReloadAfterEdit = false;
const dirty = computed(() => editing.value && draft.value !== editBaseBody.value);

// 작업 실패 문구. 온보딩과 달리 이 화면에는 설정 버튼이 있어 로그 위치만 알린다
const failText = (what, job) =>
  `${what}에 실패했습니다. ${job.error_message.replace(/^[A-Z_]+: /, "")}` +
  (isDesktop ? " 자세한 기록은 설정의 [문제 해결 로그]에 있습니다." : "");

async function runDreamingNow() {
  if (dreaming.value) return;
  dreaming.value = true;
  saveError.value = "";
  notice.value = "";
  noticeProposalLink.value = false;
  try {
    const { job_id: jobId } = await api("/wiki/dreaming/run/", { method: "POST", body: {} });
    const job = await waitForJob(jobId);
    await pages.load();
    // 지금 보이는 화면이 받는다: 이 화면의 결과 안내, 제안 목록, AppShell의 고아 정리 대화상자
    window.dispatchEvent(new CustomEvent("wikify:dreaming-finished", { detail: job }));
  } catch (e) {
    saveError.value = errorText(e);
  } finally {
    dreaming.value = false;
  }
}

function onDreamed({ detail: job }) {
  if (job.status === "failed") {
    saveError.value = `${failText("Dreaming", job)} 처리하지 못한 원문은 다음 Dreaming에서 다시 시도합니다.`;
    return;
  }
  const s = job.result_summary;
  const failed = s.failed_source_version_ids.length;
  notice.value =
    `Dreaming 완료: 원문 ${s.sources_read}건 처리, 위키 변경 ${s.pages_updated + s.pages_created}건, 제안 ${s.proposals_created}건.` +
    (failed ? ` 원문 ${failed}건은 처리하지 못해 다음 Dreaming에서 다시 시도합니다.` : "");
  noticeProposalLink.value = s.proposals_created > 0;
  if (editing.value) pendingReloadAfterEdit = true;
  else if (currentSlug() !== null) open(currentSlug());
}

async function startCompaction() {
  if (!pageReady.value || compacting.value) return;
  compacting.value = true;
  saveError.value = "";
  notice.value = "";
  noticeProposalLink.value = false;
  const { id, title } = page.value;
  try {
    const { job_id: jobId } = await api(`/wiki/pages/${id}/compact/`, { method: "POST", body: {} });
    const job = await waitForJob(jobId);
    pages.load().catch(() => {});
    window.dispatchEvent(new CustomEvent("wikify:compaction-finished", { detail: { job, title } }));
  } catch (e) {
    saveError.value = errorText(e);
  } finally {
    compacting.value = false;
  }
}

function onCompacted({ detail: { job, title } }) {
  if (job.status === "failed") {
    saveError.value = failText(`‘${title}’ 문서 다듬기`, job);
    return;
  }
  const { unchanged } = job.result_summary;
  notice.value = unchanged
    ? `‘${title}’ 문서가 이미 정리된 상태라 새 제안을 만들지 않았습니다.`
    : `‘${title}’ 문서 다듬기 제안을 만들었습니다. Diff를 확인한 뒤 반영하세요.`;
  noticeProposalLink.value = !unchanged;
}

// 다음 문서를 불러오는 동안에는 화면의 page가 아직 이전 문서다
const pageReady = computed(() => !!page.value && page.value.slug === currentSlug());

function startEdit() {
  if (!pageReady.value) return;
  editBaseVersion.value = page.value.current_version_no;
  editBaseBody.value = page.value.version.body_md;
  draft.value = editBaseBody.value;
  conflict.value = null;
  saveError.value = notice.value = "";
  editing.value = true;
}

// 데스크톱의 window.confirm은 dialog 플러그인이 바꾼 비동기 함수라 항상 기다린다
async function cancelEdit() {
  if (dirty.value && !(await window.confirm("저장하지 않은 변경 사항을 버릴까요?"))) return;
  const shouldReload = Boolean(conflict.value || pendingReloadAfterEdit);
  editing.value = false;
  editBaseVersion.value = null;
  editBaseBody.value = "";
  conflict.value = null;
  pendingReloadAfterEdit = false;
  // 409 또는 편집 중 Dreaming 완료 뒤라면 화면의 버전은 이미 다른 저장에 밀린 옛 버전이다
  if (shouldReload && currentSlug()) {
    open(currentSlug());
  }
}

async function save() {
  if (saving.value || !dirty.value) return;
  saving.value = true;
  saveError.value = "";
  try {
    const data = await api(`/wiki/pages/${page.value.id}/`, {
      method: "PUT",
      body: {
        base_version_no: editBaseVersion.value,
        body_md: draft.value,
        change_summary: "직접 편집",
      },
    });
    pages.load().catch(() => {});
    if (data.slug !== currentSlug()) return; // 저장하는 사이 다른 문서로 옮겼다
    show(data);
    editBaseVersion.value = null;
    editBaseBody.value = "";
    editing.value = false;
    conflict.value = null;
    notice.value = `저장했습니다 (버전 ${data.current_version_no}).`;
  } catch (e) {
    if (e instanceof ApiError && e.code === "VERSION_CONFLICT") conflict.value = e.detail;
    else saveError.value = errorText(e);
  } finally {
    saving.value = false;
  }
}

async function loadLatest() {
  if (
    !(await window.confirm(
      "지금 초안을 버리고 최신본을 불러올까요? 남길 내용은 먼저 복사해 두세요."
    ))
  )
    return;
  try {
    // 새 기준 버전 번호와 문장·출처까지 함께 받는다
    const data = await api(`/wiki/pages/${page.value.id}/`);
    if (data.slug !== currentSlug()) return;
    show(data);
    editBaseVersion.value = data.current_version_no;
    editBaseBody.value = data.version.body_md;
    draft.value = data.version.body_md;
    conflict.value = null;
    editorKey.value += 1;
  } catch (e) {
    saveError.value = errorText(e);
  }
}

const confirmLeave = () =>
  !dirty.value || window.confirm("저장하지 않은 변경 사항이 있습니다. 이 화면을 떠날까요?");
onBeforeRouteLeave(confirmLeave);
// 문서 사이 이동은 같은 화면의 slug만 바뀌므로 여기서도 막는다
onBeforeRouteUpdate(async (to, from) => {
  if (to.params.slug === from.params.slug) return;
  if (!(await confirmLeave())) return false;
  editing.value = false;
  editBaseVersion.value = null;
  editBaseBody.value = "";
  conflict.value = null;
  pendingReloadAfterEdit = false;
  notice.value = "";
  noticeProposalLink.value = false;
  saveError.value = "";
});

function onBeforeUnload(e) {
  if (!dirty.value) return;
  e.preventDefault();
  e.returnValue = "";
}
onMounted(() => {
  window.addEventListener("beforeunload", onBeforeUnload);
  window.addEventListener("wikify:dreaming-finished", onDreamed);
  window.addEventListener("wikify:compaction-finished", onCompacted);
});
onBeforeUnmount(() => {
  window.removeEventListener("beforeunload", onBeforeUnload);
  window.removeEventListener("wikify:dreaming-finished", onDreamed);
  window.removeEventListener("wikify:compaction-finished", onCompacted);
});
const exporting = ref(false);
async function saveFile(vault) {
  exporting.value = true;
  try {
    await invoke("export_wiki", { pageId: vault ? null : page.value.id });
  } catch {
    window.alert("파일을 저장하지 못했습니다. 출처와 저장 위치를 확인하세요.");
  } finally {
    exporting.value = false;
  }
}
</script>

<template>
  <AppShell :panel-open="panelOpen">
    <template #rail>
      <LibraryNav
        :pages="pages.pages"
        :loading="!pages.loaded && problem !== 'error'"
        :active-slug="page?.slug || ''"
        :bodies="bodies"
        :headings="page && !editing ? doc.headings : []"
        @navigate="go"
      />
    </template>
    <template #crumbs>
      <span>위키</span>
      <template v-if="page">
        <span class="sep" aria-hidden="true">/</span>
        <strong>{{ page.title }}</strong>
      </template>
    </template>
    <template #actions>
      <template v-if="editing">
        <span class="bar-status" role="status">
          {{ dirty ? "저장하지 않은 변경 사항" : "편집 중" }}
        </span>
        <button type="button" class="btn" :aria-pressed="preview" @click="preview = !preview">
          미리보기
        </button>
        <button type="button" class="btn" @click="cancelEdit">취소</button>
        <button
          type="button"
          class="btn btn-primary"
          title="Ctrl/⌘ + S"
          :disabled="saving || !dirty"
          @click="save"
        >
          {{ saving ? "저장 중" : "저장" }}
        </button>
      </template>
      <template v-else>
        <span v-if="compacting" class="bar-status" role="status">
          <LoaderCircle :size="14" class="spin" aria-hidden="true" />다듬는 중…
        </span>
        <button type="button" class="btn" :disabled="dreaming" @click="runDreamingNow">
          {{ dreaming ? "Dreaming 중…" : "Dreaming 실행" }}
        </button>
        <button v-if="pageReady" type="button" class="btn" data-action="edit" @click="startEdit">
          편집
        </button>
      </template>
      <span class="bar-sep" aria-hidden="true"></span>
      <button
        type="button"
        class="btn"
        data-panel="sources"
        :aria-pressed="panelOpen && tab === 'sources'"
        @click="togglePanel('sources')"
      >
        출처
      </button>
      <!-- 핵심 기능이라 강조색으로 칠한다. 편집 중에는 [저장]만 칠한다 -->
      <button
        type="button"
        :class="['btn', { 'btn-primary': !editing }]"
        data-panel="chat"
        :aria-pressed="panelOpen && tab === 'chat'"
        @click="togglePanel('chat')"
      >
        Chat
      </button>
      <template v-if="pageReady && !editing">
        <button type="button" class="btn btn-icon" popovertarget="doc-menu" aria-label="문서 메뉴">
          <Ellipsis :size="16" />
        </button>
        <div id="doc-menu" popover class="menu">
          <template v-if="isDesktop">
            <button type="button" class="nav-row" :disabled="exporting" @click="saveFile(false)">
              현재 위키 내보내기 (.md)
            </button>
            <button type="button" class="nav-row" :disabled="exporting" @click="saveFile(true)">
              전체 Vault 내보내기 (.zip)
            </button>
          </template>
          <button
            type="button"
            class="nav-row"
            popovertarget="doc-menu"
            popovertargetaction="hide"
            :disabled="compacting"
            @click="startCompaction"
          >
            <span>문서 다듬기</span>
            <small v-if="page.needs_compaction" class="count">권장</small>
          </button>
          <RouterLink class="nav-row" :to="{ name: 'history', params: { slug: page.slug } }">
            <span>버전 기록</span>
          </RouterLink>
        </div>
      </template>
    </template>

    <BriefingCard @open-page="openPage" />
    <main ref="scroller" class="page">
      <div class="doc">
        <template v-if="page">
          <h1 class="doc-title">{{ page.title }}</h1>
          <p class="doc-meta">
            <RouterLink :to="{ name: 'history', params: { slug: page.slug } }">
              버전 {{ page.current_version_no }}
            </RouterLink>
            <span>인용 {{ doc.cites.length }}개</span>
            <span v-if="page.user_edited">직접 편집됨</span>
            <span v-if="page.needs_compaction">
              패치 {{ page.versions_since_compaction }}회 누적, 다듬기 권장
            </span>
          </p>
          <p v-if="notice" class="notice" role="status">
            {{ notice }}
            <RouterLink v-if="noticeProposalLink" to="/proposals">제안 검수 열기</RouterLink>
          </p>
          <p v-if="!editing && saveError" class="save-error" role="alert">{{ saveError }}</p>

          <template v-if="editing">
            <div v-if="conflict" class="conflict">
              <p role="alert">
                다른 곳에서 이 문서가 먼저 저장되어(현재 버전 {{ conflict.current_version_no }})
                저장하지 못했습니다. 내 초안은 편집기에 그대로 있습니다. 남길 내용을 복사한 뒤
                최신본을 불러와 다시 고쳐 주세요.
              </p>
              <button type="button" class="btn btn-outline" @click="loadLatest">
                최신본 불러오기
              </button>
              <details class="conflict-copy">
                <summary>최신 저장본 보기 (버전 {{ conflict.current_version_no }})</summary>
                <pre tabindex="0">{{ conflict.latest_body_md }}</pre>
              </details>
            </div>
            <p v-if="saveError" class="save-error" role="alert">{{ saveError }}</p>
            <WikiEditor
              :key="editorKey"
              v-model="draft"
              v-model:preview="preview"
              @save="save"
              @cite="onCite"
            />
          </template>
          <WikiReader
            v-else
            :doc="doc"
            :slug="page.slug"
            :supplement="page.version?.metadata_json?.supplement_md"
            :selected="panelOpen && tab === 'sources' ? selected : null"
            @cite="onCite"
          />
        </template>

        <div v-else-if="problem === 'missing'" class="empty">
          <b>문서를 찾을 수 없습니다</b>
          <p>
            주소의 문서가 없거나, 숨겼거나 지운 문서입니다. 왼쪽 목록에서 다른 문서를 골라 주세요.
          </p>
          <RouterLink class="link" to="/wiki">첫 문서 열기</RouterLink>
        </div>
        <div v-else-if="problem === 'empty'" class="empty">
          <b>아직 위키 문서가 없습니다</b>
          <p>원문을 고르고 위키 만들기를 누르면 개념별 위키 문서가 만들어집니다.</p>
          <RouterLink class="link" to="/sources">원문 고르러 가기</RouterLink>
          <p v-if="notice" class="notice" role="status">{{ notice }}</p>
          <p v-if="saveError" class="save-error" role="alert">{{ saveError }}</p>
        </div>
        <div v-else-if="problem === 'error'" class="empty" role="alert">
          <b>문서를 불러오지 못했습니다</b>
          <p>{{ errorMessage }}</p>
          <button type="button" class="link" @click="open(currentSlug())">다시 시도</button>
        </div>
        <template v-else>
          <p class="sr-only" role="status">문서를 불러오는 중입니다.</p>
          <div class="skeleton" aria-hidden="true">
            <div class="doc-title"><i style="width: 40%"></i></div>
            <div class="doc-meta"><i style="width: 136px"></i></div>
            <div class="prose">
              <h2><i style="width: 18%"></i></h2>
              <p><i></i><i></i><i style="width: 56%"></i></p>
              <h2><i style="width: 24%"></i></h2>
              <p><i></i><i style="width: 92%"></i><i></i><i style="width: 40%"></i></p>
            </div>
          </div>
        </template>
      </div>
    </main>

    <template #panel>
      <CitationInspector
        v-model:selected="selected"
        v-model:tab="tab"
        :sentences="page?.version.sentences || []"
        :sections="doc.sections"
        @open-citation="onChatCitation"
        @run-dreaming="runDreamingNow"
        @close="panelOpen = false"
      />
    </template>
  </AppShell>
</template>

<style scoped>
/* 긴 문서를 내려 읽는 중에 끝난 작업의 오류도 보이게 붙여 둔다 */
.doc > .save-error {
  position: sticky;
  top: 8px;
  z-index: 1;
}
/* 409 동시 편집 충돌: 초안은 그대로 두고, 무엇이 일어났고 다음에 무엇을 할지만 말한다 */
.conflict {
  display: grid;
  gap: 12px;
  justify-items: start;
  margin-top: 16px;
  padding: 12px 16px;
  border-radius: var(--radius);
  background: var(--danger-tint);
  word-break: keep-all;
}
.conflict-copy {
  width: 100%;
  color: var(--ink-2);
}
.conflict-copy pre {
  max-height: 240px;
  margin: 8px 0 0;
  padding: 12px;
  overflow: auto;
  border-radius: 4px;
  color: var(--ink);
  font: 13px/1.6 var(--mono);
  white-space: pre-wrap;
  background: var(--canvas);
}
</style>
