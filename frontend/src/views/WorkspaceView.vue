<script setup>
// S03 위키 워크스페이스: 좌측 문서 목록·목차, 가운데 본문(브리핑·표지·직접 편집), 우측 출처 노트·질문하기
import {
  computed,
  defineAsyncComponent,
  nextTick,
  onBeforeUnmount,
  onMounted,
  reactive,
  ref,
  watch,
} from "vue";
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from "vue-router";
import {
  BookMarked,
  ChevronRight,
  History,
  Library,
  PenLine,
  Quote,
  RefreshCw,
  Save,
  Sparkles,
} from "lucide-vue-next";
import { api, ApiError, errorText, waitForJob } from "@/api/client";
import { renderWiki } from "@/lib/markdown";
import { usePagesStore } from "@/stores/pages";
import cover from "@/assets/cover-book.jpg";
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
  if (!el) return window.scrollTo(0, 0);
  el.scrollIntoView({ block: "start" });
  el.focus({ preventScroll: true });
}

function onCite(n) {
  selected.value = n;
  tab.value = "sources";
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
const compacting = ref(false);
const dreaming = ref(false);
const briefingKey = ref(0);
let compactTimer = null;
let dreamController = null;
let pendingReloadAfterEdit = false;
const dirty = computed(() => editing.value && draft.value !== editBaseBody.value);

function stopCompactPoll() {
  if (compactTimer) {
    clearTimeout(compactTimer);
    compactTimer = null;
  }
}

async function runDreamingNow() {
  if (dreaming.value) return;
  dreaming.value = true;
  saveError.value = "";
  notice.value = "";
  noticeProposalLink.value = false;
  dreamController = new AbortController();
  try {
    const { job_id: jobId } = await api("/wiki/dreaming/run/", { method: "POST", body: {} });
    const job = await waitForJob(jobId, () => {}, dreamController.signal);
    if (job.status === "succeeded") {
      const s = job.result_summary || {};
      const read = s.sources_read ?? 0;
      const updated = (s.pages_updated ?? 0) + (s.pages_created ?? 0);
      const proposals = s.proposals_created ?? 0;
      notice.value = `Dreaming 완료: 원문 ${read}건 처리, 위키 ${updated}건 반영, 제안 ${proposals}건`;
      noticeProposalLink.value = proposals > 0;
      await pages.load();
      briefingKey.value += 1;
      if (editing.value) {
        pendingReloadAfterEdit = true;
      } else if (currentSlug()) {
        await open(currentSlug());
      }
    } else {
      saveError.value = job.error_message || "Dreaming 실행에 실패했습니다.";
    }
  } catch (e) {
    if (e?.name !== "AbortError") saveError.value = errorText(e);
  } finally {
    dreaming.value = false;
    dreamController = null;
  }
}

async function startCompaction() {
  if (!pageReady.value || compacting.value) return;
  compacting.value = true;
  saveError.value = "";
  notice.value = "";
  noticeProposalLink.value = false;
  const pageId = page.value.id;
  try {
    const { job_id: jobId } = await api(`/wiki/pages/${pageId}/compact/`, {
      method: "POST",
      body: {},
    });
    const poll = async () => {
      try {
        const job = await api(`/jobs/${jobId}/`);
        if (job.status === "queued" || job.status === "running") {
          compactTimer = setTimeout(poll, 1000);
          return;
        }
        compacting.value = false;
        if (job.status === "succeeded") {
          if (job.result_summary?.unchanged) {
            notice.value = "현재 문서가 이미 정리된 상태라 새 제안을 만들지 않았습니다.";
          } else {
            notice.value = "문서 다듬기 제안을 만들었습니다. Diff를 확인한 뒤 반영하세요.";
            noticeProposalLink.value = true;
          }
          pages.load().catch(() => {});
        } else {
          saveError.value = job.error_message || "문서 다듬기에 실패했습니다.";
        }
      } catch (e) {
        compacting.value = false;
        saveError.value = errorText(e);
      }
    };
    await poll();
  } catch (e) {
    compacting.value = false;
    saveError.value = errorText(e);
  }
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

function cancelEdit() {
  if (dirty.value && !window.confirm("저장하지 않은 변경 사항을 버릴까요?")) return;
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
  if (!window.confirm("지금 초안을 버리고 최신본을 불러올까요? 남길 내용은 먼저 복사해 두세요."))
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
onBeforeRouteUpdate((to, from) => {
  if (to.params.slug === from.params.slug) return;
  if (!confirmLeave()) return false;
  editing.value = false;
  editBaseVersion.value = null;
  editBaseBody.value = "";
  conflict.value = null;
  pendingReloadAfterEdit = false;
  notice.value = "";
  noticeProposalLink.value = false;
  saveError.value = "";
  stopCompactPoll();
  dreamController?.abort();
  compacting.value = false;
  dreaming.value = false;
});

function onBeforeUnload(e) {
  if (!dirty.value) return;
  e.preventDefault();
  e.returnValue = "";
}
onMounted(() => window.addEventListener("beforeunload", onBeforeUnload));
onBeforeUnmount(() => {
  stopCompactPoll();
  dreamController?.abort();
  window.removeEventListener("beforeunload", onBeforeUnload);
});
</script>

<template>
  <AppShell>
    <template #rail>
      <LibraryNav
        :pages="pages.pages"
        :active-slug="page?.slug || ''"
        :bodies="bodies"
        :headings="page && !editing ? doc.headings : []"
        @navigate="go"
      />
    </template>
    <template #crumbs>
      <Library :size="16" aria-hidden="true" />
      <span>라이브러리</span>
      <template v-if="page">
        <ChevronRight :size="13" aria-hidden="true" />
        <strong>{{ page.title }}</strong>
      </template>
    </template>
    <template #actions>
      <template v-if="editing">
        <button type="button" class="subtle" @click="cancelEdit">취소</button>
        <button type="button" class="primary" :disabled="saving || !dirty" @click="save">
          <Save :size="16" aria-hidden="true" />{{ saving ? "저장 중" : "저장" }}
        </button>
      </template>
      <template v-else>
        <button type="button" class="subtle" :disabled="dreaming" @click="runDreamingNow">
          <RefreshCw :size="16" :class="{ spin: dreaming }" aria-hidden="true" />{{
            dreaming ? "Dreaming 중…" : "Dreaming 실행"
          }}
        </button>
        <template v-if="pageReady">
          <button
            type="button"
            class="subtle compact-btn"
            :class="{ recommended: page.needs_compaction }"
            :disabled="compacting"
            @click="startCompaction"
          >
            <Sparkles :size="16" aria-hidden="true" />{{
              compacting
                ? "다듬는 중…"
                : page.needs_compaction
                  ? "문서 다듬기 권장"
                  : "문서 다듬기"
            }}
          </button>
          <RouterLink
            class="subtle history-link"
            :to="{ name: 'history', params: { slug: page.slug } }"
          >
            <History :size="16" aria-hidden="true" />버전 기록
          </RouterLink>
          <button type="button" class="primary" @click="startEdit">
            <PenLine :size="16" aria-hidden="true" />문서 편집
          </button>
        </template>
      </template>
    </template>

    <div class="pages">
      <main class="reader">
        <BriefingCard :key="briefingKey" @open-page="openPage" />
        <template v-if="page">
          <div class="cover">
            <div class="cover-title">
              <h1>{{ page.title }}</h1>
            </div>
            <img :src="cover" class="cover-art" alt="" width="215" height="145" />
          </div>
          <div class="doc-meta">
            <span><BookMarked :size="15" aria-hidden="true" />개념 위키</span>
            <span><Quote :size="14" aria-hidden="true" />인용 {{ doc.cites.length }}개</span>
            <span><History :size="14" aria-hidden="true" />버전 {{ page.current_version_no }}</span>
            <span v-if="page.user_edited"
              ><PenLine :size="14" aria-hidden="true" />직접 편집됨</span
            >
            <span v-if="page.needs_compaction" class="compact-badge">
              <Sparkles :size="14" aria-hidden="true" />패치 {{ page.versions_since_compaction }}회
              누적 · 다듬기 권장
            </span>
          </div>
          <p v-if="notice" class="notice" role="status">
            {{ notice }}
            <RouterLink v-if="noticeProposalLink" to="/proposals">제안 검수 열기</RouterLink>
          </p>
          <p v-if="!editing && saveError" class="save-error" role="alert">{{ saveError }}</p>

          <template v-if="editing">
            <div class="edit-state" role="status">
              <i aria-hidden="true"></i>{{ dirty ? "저장하지 않은 변경 사항" : "편집 중" }}
              <small>Ctrl/⌘ + S로 저장</small>
            </div>
            <div v-if="conflict" class="save-error" role="alert">
              다른 곳에서 이 문서가 먼저 저장되어(현재 버전 {{ conflict.current_version_no }})
              저장하지 못했습니다. 내 초안은 편집기에 그대로 있습니다. 남길 내용을 복사한 뒤
              최신본을 불러와 다시 고쳐 주세요.
              <button type="button" @click="loadLatest">최신본 불러오기</button>
            </div>
            <details v-if="conflict" class="conflict-copy">
              <summary>최신 저장본 보기 (버전 {{ conflict.current_version_no }})</summary>
              <pre tabindex="0">{{ conflict.latest_body_md }}</pre>
            </details>
            <p v-if="saveError" class="save-error" role="alert">{{ saveError }}</p>
            <WikiEditor :key="editorKey" v-model="draft" @save="save" @cite="onCite" />
          </template>
          <WikiReader v-else :doc="doc" :slug="page.slug" :selected="selected" @cite="onCite" />
        </template>

        <div v-else-if="problem === 'missing'" class="empty state">
          <b>문서를 찾을 수 없습니다</b>
          <p>주소의 문서가 없거나 지워졌습니다. 왼쪽 목록에서 다른 문서를 골라 주세요.</p>
          <RouterLink to="/wiki">첫 문서 열기</RouterLink>
        </div>
        <div v-else-if="problem === 'empty'" class="empty state">
          <b>아직 위키 문서가 없습니다</b>
          <p>원문을 등록하고 컴파일하면 개념별 위키 문서가 만들어집니다.</p>
          <RouterLink to="/sources">원문 등록하러 가기</RouterLink>
        </div>
        <div v-else-if="problem === 'error'" class="empty state" role="alert">
          <b>문서를 불러오지 못했습니다</b>
          <p>{{ errorMessage }}</p>
          <button type="button" @click="open(currentSlug())">다시 시도</button>
        </div>
        <p v-else class="empty state" role="status">문서를 불러오는 중입니다.</p>
      </main>

      <CitationInspector
        v-model:selected="selected"
        v-model:tab="tab"
        :sentences="page?.version.sentences || []"
        :sections="doc.sections"
        @open-citation="onChatCitation"
      />
    </div>
  </AppShell>
</template>

<style scoped>
.history-link {
  display: flex;
  align-items: center;
  gap: 6px;
  border-radius: 7px;
  color: var(--text);
  text-decoration: none;
}
.history-link:hover {
  background: var(--blue-wash);
}
.compact-btn.recommended {
  color: var(--blue);
  background: var(--blue-wash);
}
.compact-badge {
  color: var(--blue);
  font-weight: 600;
}
.primary:disabled {
  opacity: 0.55;
  cursor: default;
}
.state {
  margin-top: 24px;
  font-size: 15px;
}
.state b {
  color: var(--ink);
}
@media (max-width: 920px) {
  /* 모바일에서는 출처 노트를 본문 아래에 쌓는다 (전역 CSS는 시트로 띄우려고 숨긴다) */
  .pages > .inspector {
    display: block;
    position: static;
    height: auto;
    border-left: 0;
    border-top: 1px solid var(--line);
  }
}
</style>
