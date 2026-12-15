<script setup>
// 렌더링한 위키 본문과 "연결된 문서". 내부 링크는 라우터로 열고, [n]은 cite(n)로 올린다
import { computed, ref, watchPostEffect } from "vue";
import { useRouter } from "vue-router";
import { usePagesStore } from "@/stores/pages";

const props = defineProps({
  doc: { type: Object, required: true }, // renderWiki() 결과
  slug: { type: String, default: "" },
  selected: { type: Number, default: null },
});
const emit = defineEmits(["cite"]);

const router = useRouter();
const pages = usePagesStore();
const article = ref(null);
const related = computed(() =>
  props.doc.links.filter((s) => s !== props.slug).map((s) => pages.bySlug[s])
);

function onClick(e) {
  const link = e.target.closest("a[data-doc]");
  if (link && !(e.metaKey || e.ctrlKey || e.shiftKey || e.altKey)) {
    e.preventDefault();
    router.push({ name: "wiki", params: { slug: link.dataset.doc } });
    return;
  }
  const cite = e.target.closest("button.cite");
  if (cite) emit("cite", Number(cite.dataset.n));
}

// 출처 노트에서 고른 번호를 본문 [n]에도 표시한다. v-html이 다시 그려진 뒤에 돌아야 한다
watchPostEffect(() => {
  const n = props.selected;
  if (!props.doc.html || !article.value) return;
  for (const el of article.value.querySelectorAll("button.cite")) {
    el.setAttribute("aria-current", String(Number(el.dataset.n) === n));
  }
});
</script>

<template>
  <!-- eslint-disable-next-line vue/no-v-html -- lib/markdown.js가 html:false로 만들고 삽입 글자를 모두 이스케이프한다 -->
  <article ref="article" class="prose" @click="onClick" v-html="doc.html"></article>
  <nav v-if="related.length" class="related" aria-labelledby="related-title">
    <h2 id="related-title">연결된 문서</h2>
    <RouterLink
      v-for="p in related"
      :key="p.slug"
      class="link"
      :to="{ name: 'wiki', params: { slug: p.slug } }"
    >
      {{ p.title }}
    </RouterLink>
  </nav>
</template>

<style scoped>
.related {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
  margin-top: 48px;
  padding-top: 16px;
  border-top: 1px solid var(--hairline);
}
.related h2 {
  width: 100%;
  color: var(--ink-2);
  font-size: 12px;
  font-weight: 500;
}
</style>
