<script setup>
// S03 사이드바: 문서 검색·목록(승인 대기 건수)·현재 문서 목차
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { Search, X } from "lucide-vue-next";

const props = defineProps({
  pages: { type: Array, required: true },
  loading: { type: Boolean, default: false },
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
  if (
    e.defaultPrevented ||
    e.repeat ||
    e.keyCode === 229 ||
    document.querySelector("dialog[open]") ||
    e.key !== "/" ||
    e.isComposing ||
    e.metaKey ||
    e.ctrlKey ||
    e.altKey
  )
    return;
  if (e.target.closest?.("input, textarea, select, [contenteditable], .cm-editor")) return;
  e.preventDefault();
  input.value?.focus();
}
const route = useRoute(),
  router = useRouter();
onMounted(() => {
  document.addEventListener("keydown", onKeydown);
  if (route.query.search === "1") {
    input.value?.focus();
    router.replace({ path: route.path, query: {} });
  }
});
onBeforeUnmount(() => document.removeEventListener("keydown", onKeydown));
</script>

<template>
  <nav class="library" aria-label="위키 문서 목록">
    <div class="search">
      <Search :size="14" aria-hidden="true" />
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
        <X :size="14" />
      </button>
      <kbd v-else aria-hidden="true">/</kbd>
    </div>

    <div class="side-label">
      <h2>{{ searching ? "검색 결과" : "문서" }}</h2>
      <span v-show="searching" class="count" role="status">
        {{ results.length }}<span class="sr-only">개</span>
      </span>
    </div>
    <ul v-if="loading" class="skeleton" aria-hidden="true">
      <li v-for="w in [72, 56, 64, 48]" :key="w" class="nav-row">
        <i :style="{ width: `${w}%` }"></i>
      </li>
    </ul>
    <ul v-else>
      <li v-for="p in results" :key="p.id">
        <button
          type="button"
          class="nav-row"
          :aria-current="p.slug === activeSlug ? 'page' : undefined"
          @click="open(p.slug)"
        >
          <span>{{ p.title }}</span>
          <small
            v-if="p.pending_proposal_count"
            class="count"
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
      <button type="button" class="link" @click="clear">전체 문서 보기</button>
    </div>

    <template v-if="headings.length">
      <div class="side-label"><h2>목차</h2></div>
      <button
        v-for="h in headings"
        :key="h.id"
        type="button"
        class="nav-row toc"
        :class="{ sub: h.level === 3 }"
        @click="scrollTo(h.id)"
      >
        <span>{{ h.text }}</span>
      </button>
    </template>
  </nav>
</template>

<style scoped>
.library {
  padding: 12px 8px 16px;
}
ul {
  padding: 0;
  list-style: none;
}
.search {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 28px;
  padding: 0 8px;
  border-radius: var(--radius);
  color: var(--ink-2);
  background: var(--hover);
}
.search:focus-within {
  outline: 2px solid var(--accent);
  outline-offset: -1px;
}
.search input {
  flex: 1;
  min-width: 0;
  padding: 0;
  border: 0;
  outline: 0;
  color: var(--ink);
  font-size: 13px;
  background: none;
}
.search input::placeholder {
  color: var(--ink-2);
}
.search button {
  display: grid;
  color: var(--ink-2);
}
kbd {
  font: 12px var(--font);
}
.empty {
  padding: 8px;
  font-size: 13px;
}
.toc {
  color: var(--ink-2);
  font-size: 13px;
}
.toc.sub {
  padding-left: 24px;
}
</style>
