<script setup>
// S03 위키 워크스페이스: 좌측 문서 목록·목차, 가운데 본문(브리핑·표지), 우측 출처 노트·질문하기
import { computed, nextTick, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { BookMarked, ChevronRight, History, Library, PenLine, Quote } from "lucide-vue-next";
import { api } from "@/api/client";
import { renderWiki } from "@/lib/markdown";
import { usePagesStore } from "@/stores/pages";
import cover from "@/assets/cover-book.jpg";
import AppShell from "@/components/AppShell.vue";
import BriefingCard from "@/components/BriefingCard.vue";
import CitationInspector from "@/components/CitationInspector.vue";
import LibraryNav from "@/components/LibraryNav.vue";
import WikiReader from "@/components/WikiReader.vue";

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
    show(data);
    const first = data.version.sentences[0];
    selected.value = first ? Number(first.sentence_id.slice(1)) : null;
    nextTick(scrollToSection);
  } catch (e) {
    if (currentSlug() !== slug) return;
    page.value = null;
    problem.value = "error";
    errorMessage.value = e.message;
  }
}
watch(currentSlug, (slug) => slug !== null && open(slug), { immediate: true });

function show(data) {
  page.value = data;
  bodies[data.slug] = data.version.body_md;
  problem.value = "";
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
</script>

<template>
  <AppShell>
    <template #rail>
      <LibraryNav
        :pages="pages.pages"
        :active-slug="page?.slug || ''"
        :bodies="bodies"
        :headings="page ? doc.headings : []"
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
      <template v-if="page">
        <RouterLink
          class="subtle history-link"
          :to="{ name: 'history', params: { slug: page.slug } }"
        >
          <History :size="16" aria-hidden="true" />버전 기록
        </RouterLink>
      </template>
    </template>

    <div class="pages">
      <main class="reader">
        <BriefingCard @open-page="openPage" />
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
          </div>
          <WikiReader :doc="doc" :slug="page.slug" :selected="selected" @cite="onCite" />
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
