<script setup>
// S03 우측 패널: 출처(위키 문장 ↔ 수집 당시 원문 대조)와 Chat(챗봇). 어느 쪽을 보일지는 상단 바가 tab으로 정한다
import { computed, nextTick, reactive, watch } from "vue";
import { ChevronDown, ChevronUp, X } from "lucide-vue-next";
import { api } from "@/api/client";
import { formatDate } from "@/lib/format";
import { plainText } from "@/lib/markdown";
import ChatPanel from "@/components/ChatPanel.vue";

const props = defineProps({
  sentences: { type: Array, required: true }, // version.sentences
  sections: { type: Object, required: true }, // {n: 소제목} (renderWiki 결과)
});
const emit = defineEmits(["open-citation", "run-dreaming", "close"]);
const selected = defineModel("selected", { type: Number, default: null });
const tab = defineModel("tab", { type: String, default: "sources" });

const numberOf = (s) => Number(s.sentence_id.slice(1));
const index = computed(() => props.sentences.findIndex((s) => numberOf(s) === selected.value));
const sentence = computed(() => props.sentences[index.value]);

// 이전·다음 인용으로 옮기고, 본문의 그 [n]이 화면 밖이면 보이는 데까지만 스크롤한다
function step(delta) {
  const next = props.sentences[index.value + delta];
  if (!next) return;
  selected.value = numberOf(next);
  nextTick(() =>
    document
      .querySelector(`.prose button.cite[data-n="${selected.value}"]`)
      ?.scrollIntoView({ block: "nearest" })
  );
}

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
  return first && first !== version ? `${version} 수집, 최초 수집 ${first}` : `${version} 수집`;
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
  <header class="panel-head">
    <h2>{{ tab === "sources" ? "출처" : "Chat" }}</h2>
    <template v-if="tab === 'sources' && sentences.length">
      <span class="step">{{ index < 0 ? "–" : index + 1 }} / {{ sentences.length }}</span>
      <button
        type="button"
        class="btn btn-icon"
        aria-label="이전 인용"
        :disabled="index <= 0"
        @click="step(-1)"
      >
        <ChevronUp :size="16" />
      </button>
      <button
        type="button"
        class="btn btn-icon"
        aria-label="다음 인용"
        :disabled="index >= sentences.length - 1"
        @click="step(1)"
      >
        <ChevronDown :size="16" />
      </button>
    </template>
    <button type="button" class="btn btn-icon" aria-label="패널 닫기" @click="emit('close')">
      <X :size="16" />
    </button>
  </header>

  <div v-show="tab === 'sources'" class="panel-scroll evidence">
    <p v-if="!sentences.length" class="empty">현재 본문에 연결된 인용이 없습니다.</p>
    <p v-else-if="!sentence" class="empty">
      인용 [{{ selected }}]에 연결된 문장이 없습니다. 직접 편집으로 새로 넣은 번호일 수 있습니다.
    </p>
    <template v-else>
      <section>
        <h3>
          위키 문장<span class="cite on">[{{ selected }}]</span>
          <small v-if="sections[selected]">{{ sections[selected] }}</small>
        </h3>
        <p class="claim">{{ plainText(sentence.text) }}</p>
        <p v-if="sentence.user_edited" class="hint">
          직접 편집한 문장입니다. 아래 원문과 대조해 주세요.
        </p>
      </section>
      <p v-if="!papers.length" class="empty">이 문장에 연결된 출처가 없습니다.</p>
      <p v-if="papers.some((p) => p.loading)" class="sr-only" role="status">
        원문 구간을 불러오는 중입니다.
      </p>
      <section v-for="p in papers" :key="p.id">
        <h3>수집 당시 원문</h3>
        <template v-if="p.chunk">
          <p class="source-name">{{ p.chunk.document.title }}</p>
          <p class="source-meta">
            <span>{{
              TYPE_LABEL[p.chunk.document.source_type] ?? p.chunk.document.source_type
            }}</span>
            <span>버전 {{ p.chunk.version_no }}</span>
            <span>{{ collected(p.chunk) }}</span>
            <span>{{ p.chunk.ordinal }}번째 구간</span>
          </p>
        </template>
        <div v-else-if="p.loading" class="skeleton" aria-hidden="true">
          <p class="source-name"><i style="width: 64%"></i></p>
          <p class="source-meta"><i style="width: 80%"></i></p>
        </div>
        <blockquote class="excerpt">
          {{ p.parts[0] }}<mark>{{ p.parts[1] }}</mark
          >{{ p.parts[2] }}
        </blockquote>
        <a v-if="p.url" class="link" :href="p.url" target="_blank" rel="noopener">
          원본 열기<span class="sr-only">(새 탭)</span>
        </a>
      </section>
    </template>
  </div>

  <ChatPanel
    v-show="tab === 'chat'"
    @open-citation="emit('open-citation', $event)"
    @run-dreaming="emit('run-dreaming')"
  />
</template>

<style scoped>
.evidence section + section,
.evidence section + .empty {
  margin-top: 24px;
  padding-top: 16px;
  border-top: 1px solid var(--hairline);
}
h3 {
  display: flex;
  align-items: center;
  gap: 4px;
  color: var(--ink-2);
  font-size: 12px;
  font-weight: 500;
}
h3 .cite {
  top: 0;
  cursor: default;
}
h3 small {
  margin-left: auto;
  overflow: hidden;
  font-size: 12px;
  font-weight: 400;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.claim {
  margin-top: 8px;
  line-height: 1.7;
  word-break: keep-all;
  overflow-wrap: anywhere;
}
.hint {
  margin-top: 8px;
}
.source-name {
  margin-top: 8px;
  font-weight: 500;
  overflow-wrap: anywhere;
}
.source-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 0 12px;
  margin-top: 4px;
  color: var(--ink-2);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.excerpt {
  margin: 12px 0;
  color: var(--ink-2);
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: keep-all;
  overflow-wrap: anywhere;
}
.excerpt mark {
  color: var(--ink);
}
.link {
  color: var(--ink-2);
  font-size: 13px;
}
</style>
