<script setup>
// S03 우측 패널: 출처 노트(위키 문장 ↔ 수집 당시 원문 대조)와 질문하기(챗봇)
import { computed, reactive, watch } from "vue";
import { ArrowUpRight, MessageCircle, Quote } from "lucide-vue-next";
import { api } from "@/api/client";
import { formatDate } from "@/lib/format";
import { plainText } from "@/lib/markdown";
import ChatPanel from "@/components/ChatPanel.vue";

const props = defineProps({
  sentences: { type: Array, required: true }, // version.sentences
  sections: { type: Object, required: true }, // {n: 소제목} (renderWiki 결과)
});
const emit = defineEmits(["open-citation"]);
const selected = defineModel("selected", { type: Number, default: null });
const tab = defineModel("tab", { type: String, default: "sources" });

const numberOf = (s) => Number(s.sentence_id.slice(1));
const sentence = computed(() => props.sentences.find((s) => numberOf(s) === selected.value));

// 청크는 불변(SourceVersion)이라 한 번 받은 것은 다시 부르지 않는다.
// 실패하면 상세 응답의 quote_text·original_url로 보여 준다
const chunks = reactive({});
watch(
  sentence,
  (s) => {
    for (const { source_chunk_id: id } of s?.citations || []) {
      if (chunks[id]) continue;
      chunks[id] = { loading: true };
      api(`/chunks/${id}/`)
        .then((data) => (chunks[id] = { data }))
        .catch(() => (chunks[id] = {}));
    }
  },
  { immediate: true }
);

// SourcesView.vue의 TYPE_LABEL과 같은 값. 쓰는 곳이 셋이 되면 공용 모듈로 뺀다
const TYPE_LABEL = {
  notion: "Notion",
  url: "URL",
  pdf: "PDF",
  text: "텍스트",
  topic_auto: "토픽",
  local_file: "로컬 문서",
};

// 수집 문서의 URL이라 http(s)만 링크로 연다
const safeUrl = (url) => (/^https?:\/\//i.test(url || "") ? url : null);

function collected(chunk) {
  const version = formatDate(chunk.version_collected_at);
  const first = formatDate(chunk.document.collected_at);
  return first && first !== version ? `${version} 수집 · 최초 수집 ${first}` : `${version} 수집`;
}

const papers = computed(() =>
  (sentence.value?.citations || []).map((c) => {
    const { loading, data: chunk } = chunks[c.source_chunk_id] || {};
    const at = chunk ? chunk.body_text.indexOf(c.quote_text) : -1;
    return {
      id: c.source_chunk_id,
      loading,
      chunk,
      // [앞, 인용, 뒤]. 원문에서 인용을 못 찾으면 인용문만 보인다
      parts:
        at < 0
          ? ["", c.quote_text, ""]
          : [
              chunk.body_text.slice(0, at),
              c.quote_text,
              chunk.body_text.slice(at + c.quote_text.length),
            ],
      url: safeUrl(chunk?.document.original_url || c.original_url),
    };
  })
);
</script>

<template>
  <aside class="inspector" aria-label="출처 노트와 질문하기">
    <div class="tabs" role="group" aria-label="오른쪽 패널 보기">
      <button type="button" :aria-pressed="tab === 'sources'" @click="tab = 'sources'">
        <Quote :size="18" aria-hidden="true" />출처 노트
      </button>
      <button type="button" :aria-pressed="tab === 'chat'" @click="tab = 'chat'">
        <MessageCircle :size="18" aria-hidden="true" />질문하기
      </button>
    </div>

    <div v-show="tab === 'sources'">
      <p v-if="!sentences.length" class="source-empty">현재 본문에 연결된 인용이 없습니다.</p>
      <template v-else>
        <div class="cite-switcher" role="group" aria-label="대조할 인용 선택">
          <button
            v-for="s in sentences"
            :key="s.sentence_id"
            type="button"
            :aria-pressed="numberOf(s) === selected"
            :aria-label="`인용 ${numberOf(s)} 선택`"
            @click="selected = numberOf(s)"
          >
            [{{ numberOf(s) }}]
          </button>
        </div>

        <p v-if="!sentence" class="source-empty">
          인용 [{{ selected }}]에 연결된 문장이 없습니다. 직접 편집으로 새로 넣은 번호일 수
          있습니다.
        </p>
        <template v-else>
          <div class="claim-block">
            <h3>
              위키 문장<small v-if="sections[selected]"> · {{ sections[selected] }}</small>
            </h3>
            <p>{{ plainText(sentence.text) }}</p>
            <small v-if="sentence.user_edited"
              >직접 편집한 문장입니다. 아래 원문과 대조해 주세요.</small
            >
          </div>
          <p v-if="!papers.length" class="source-empty">이 문장에 연결된 출처가 없습니다.</p>
          <section v-for="p in papers" :key="p.id" class="source-paper">
            <h3>수집 당시 원문</h3>
            <template v-if="p.chunk">
              <p class="source-name">{{ p.chunk.document.title }}</p>
              <p class="source-meta">
                {{ TYPE_LABEL[p.chunk.document.source_type] ?? p.chunk.document.source_type }} ·
                버전 {{ p.chunk.version_no }} · {{ collected(p.chunk) }} · {{ p.chunk.ordinal }}번째
                구간
              </p>
            </template>
            <p v-else-if="p.loading" class="source-meta">원문 구간을 불러오는 중입니다.</p>
            <blockquote class="excerpt">
              {{ p.parts[0] }}<mark>{{ p.parts[1] }}</mark
              >{{ p.parts[2] }}
            </blockquote>
            <a v-if="p.url" class="source-link" :href="p.url" target="_blank" rel="noopener">
              원본 열기<ArrowUpRight :size="15" aria-hidden="true" /><span class="sr-only"
                >(새 탭)</span
              >
            </a>
          </section>
        </template>
      </template>
    </div>

    <div v-show="tab === 'chat'">
      <ChatPanel @open-citation="emit('open-citation', $event)" />
    </div>
  </aside>
</template>

<style scoped>
.tabs {
  display: flex;
  gap: 4px;
  margin-bottom: 15px;
}
.tabs button {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 6px 10px;
  font-size: 16px;
  font-weight: 650;
  letter-spacing: -0.03em;
  color: var(--muted);
}
.tabs button:hover {
  background: var(--blue-wash);
}
.tabs button[aria-pressed="true"] {
  color: var(--ink);
  box-shadow: inset 0 -2px 0 var(--blue);
}
.tabs button[aria-pressed="true"] svg {
  color: var(--blue);
}
.source-paper + .source-paper {
  margin-top: 12px;
}
</style>
