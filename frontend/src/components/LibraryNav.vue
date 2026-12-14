<script setup>
// S03 좌측 레일: 문서 검색·목록(승인 대기 배지)·현재 문서 목차
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { FileText, Search, X } from "lucide-vue-next";

const props = defineProps({
  pages: { type: Array, required: true },
  activeSlug: { type: String, default: "" },
  // 지금까지 열어 본 문서의 본문 {slug: body_md}. 본문 검색은 이 범위에서만 한다
  bodies: { type: Object, required: true },
  headings: { type: Array, required: true },
});
const emit = defineEmits(["navigate"]);

const query = ref("");
const input = ref(null);
const searching = computed(() => !!query.value.trim());
const results = computed(() => {
  const words = query.value.toLowerCase().split(/\s+/).filter(Boolean);
  return props.pages.filter((p) => {
    const text = `${p.title} ${p.slug} ${props.bodies[p.slug] || ""}`.toLowerCase();
    return words.every((w) => text.includes(w));
  });
});

function open(slug) {
  query.value = "";
  emit("navigate", slug);
}

function clear() {
  query.value = "";
  input.value?.focus();
}

function scrollTo(id) {
  const el = document.getElementById(id);
  el?.scrollIntoView({ block: "start" });
  el?.focus({ preventScroll: true });
}

// "/"로 검색창에 들어간다. 입력 중(에디터·한글 조합 포함)에는 가로채지 않는다
function onKeydown(e) {
  if (e.key !== "/" || e.isComposing || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.target.closest?.("input, textarea, [contenteditable]")) return;
  e.preventDefault();
  input.value?.focus();
}
onMounted(() => document.addEventListener("keydown", onKeydown));
onBeforeUnmount(() => document.removeEventListener("keydown", onKeydown));
</script>

<template>
  <nav class="library-nav" aria-label="위키 문서 목록">
    <div class="search-field">
      <Search :size="16" aria-hidden="true" />
      <input
        ref="input"
        v-model="query"
        type="text"
        aria-label="제목과 본문 검색"
        placeholder="제목과 본문 검색"
        @keydown.esc="query = ''"
        @keydown.enter="!$event.isComposing && results.length && open(results[0].slug)"
      />
      <button v-if="query" type="button" aria-label="검색어 지우기" @click="clear">
        <X :size="16" />
      </button>
      <kbd v-else aria-hidden="true">/</kbd>
    </div>

    <div class="library-label">
      <h2>{{ searching ? "검색 결과" : "내 라이브러리" }}</h2>
      <span role="status">{{ results.length }}개</span>
    </div>
    <ul class="doc-list">
      <li v-for="p in results" :key="p.id">
        <button
          type="button"
          :aria-current="p.slug === activeSlug ? 'page' : undefined"
          @click="open(p.slug)"
        >
          <FileText :size="16" aria-hidden="true" />
          <span class="doc-name">{{ p.title }}</span>
          <small
            v-if="p.pending_proposal_count"
            class="pending"
            :title="`승인 대기 제안 ${p.pending_proposal_count}건`"
          >
            <span class="sr-only">승인 대기</span>{{ p.pending_proposal_count }}
          </small>
        </button>
      </li>
    </ul>
    <div v-if="searching && !results.length" class="empty">
      <b>검색 결과가 없습니다</b>
      <p>본문 검색은 이번에 열어 본 문서 안에서만 합니다.</p>
      <button type="button" @click="clear">전체 문서 보기</button>
    </div>

    <div v-if="headings.length" class="toc">
      <h2>문서 목차</h2>
      <button
        v-for="h in headings"
        :key="h.id"
        type="button"
        :class="{ sub: h.level === 3 }"
        @click="scrollTo(h.id)"
      >
        <span aria-hidden="true" class="section-dot"></span>{{ h.text }}
      </button>
    </div>
  </nav>
</template>

<style scoped>
.pending {
  min-width: 20px;
  padding: 0 6px;
  border-radius: 10px;
  background: var(--marker);
  color: #5b4a1c;
  font-size: 11px;
  font-weight: 650;
  line-height: 20px;
  text-align: center;
}
.toc .sub {
  padding-left: 22px;
}
</style>
