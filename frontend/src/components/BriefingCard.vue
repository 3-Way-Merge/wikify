<script setup>
// S04 모닝 브리핑(S03 상단 바 아래의 한 줄 띠). 바뀐 문서를 누르면 open-page(wiki_page_id)를 올린다
import { computed, ref, watch } from "vue";
import { X } from "lucide-vue-next";
import { api } from "@/api/client";
import { isDesktop } from "@/desktop";
import { formatDateTime } from "@/lib/format";
import { usePagesStore } from "@/stores/pages";

const emit = defineEmits(["open-page"]);

const pages = usePagesStore();
// 닫은 브리핑. 다음 Dreaming이 끝나거나 실패하면 값이 바뀌어 다시 보인다
const DISMISSED_KEY = "wikify-briefing-dismissed";

const briefing = ref(null);
const dismissed = ref(sessionStorage.getItem(DISMISSED_KEY));
const current = computed(() => briefing.value?.last_failed_at || briefing.value?.job_id);
const visible = computed(() => current.value && current.value !== dismissed.value);
// 같은 문서를 여러 번 고쳤으면 문서 수는 하나로 센다
const pageCount = computed(
  () => new Set(briefing.value.updated_pages.map((p) => p.wiki_page_id)).size
);
const nothingNew = computed(() => {
  const s = briefing.value.result_summary;
  return !s.sources_read && !s.sources_failed && !s.proposals_created && !pageCount.value;
});
const reviewHidden = () => window.dispatchEvent(new CustomEvent("wikify:review-orphans"));

// 문서 목록은 화면을 열 때, Dreaming이 끝났을 때, 숨긴 문서를 정리했을 때 새로 받는다. 브리핑도 그때 바뀐다
watch(() => pages.pages, load);
async function load() {
  try {
    briefing.value = await api("/briefing/latest/");
  } catch {
    // 브리핑은 보조 정보라 불러오지 못하면 카드를 띄우지 않는다
  }
}

function close() {
  dismissed.value = current.value;
  sessionStorage.setItem(DISMISSED_KEY, dismissed.value);
}
</script>

<template>
  <section v-if="visible" class="briefing" aria-labelledby="briefing-title">
    <div>
      <p>
        <b id="briefing-title">모닝 브리핑</b>
        <template v-if="briefing.last_failed_at">
          <time :datetime="briefing.last_failed_at">
            {{ formatDateTime(briefing.last_failed_at) }}
          </time>
          <span>
            Dreaming이 실패해 새 원문을 반영하지 못했습니다. [Dreaming 실행]으로 다시 시도하세요.
            <template v-if="isDesktop">
              원인은 설정의 [문제 해결 로그]에서 볼 수 있습니다.
            </template>
          </span>
        </template>
        <template v-if="briefing.job_id">
          <time :datetime="briefing.finished_at">{{ formatDateTime(briefing.finished_at) }}</time>
          <span v-if="nothingNew">새로 반영할 원문이 없었습니다.</span>
          <span v-else>
            원문 {{ briefing.result_summary.sources_read }}건을 읽어 문서 {{ pageCount }}건에
            반영하고 제안 {{ briefing.result_summary.proposals_created }}건을 만들었습니다.
          </span>
          <span v-if="briefing.result_summary.sources_failed">
            원문 {{ briefing.result_summary.sources_failed }}건은 처리하지 못해 다음 Dreaming에서
            다시 시도합니다.
          </span>
        </template>
        <RouterLink v-if="briefing.pending_proposal_count > 0" to="/proposals" class="link">
          승인 대기 {{ briefing.pending_proposal_count }}건 검수하기
        </RouterLink>
        <button v-if="briefing.hidden_page_count" type="button" class="link" @click="reviewHidden">
          숨긴 문서 {{ briefing.hidden_page_count }}건 확인하기
        </button>
      </p>
      <ul v-if="briefing.updated_pages.length" aria-label="바뀐 문서">
        <li v-for="(page, i) in briefing.updated_pages" :key="i">
          <button type="button" class="link" @click="emit('open-page', page.wiki_page_id)">
            {{ page.title }}
          </button>
          <span>{{ page.change_summary }}</span>
        </li>
      </ul>
    </div>
    <button type="button" class="btn btn-icon" aria-label="브리핑 닫기" @click="close">
      <X :size="16" />
    </button>
  </section>
</template>

<style scoped>
.briefing {
  display: flex;
  flex: none;
  align-items: flex-start;
  gap: 8px;
  /* 28px 줄 + 위아래 8px = 상단 바와 같은 44px. 아래 선은 안쪽 그림자로 그려 높이에 더하지 않는다 */
  padding: 8px 8px 8px 16px;
  box-shadow: inset 0 -1px 0 var(--hairline);
  color: var(--ink-2);
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  line-height: 28px;
  background: var(--sidebar);
}
.briefing > div {
  flex: 1;
  min-width: 0;
}
p {
  display: flex;
  flex-wrap: wrap;
  gap: 0 12px;
}
b {
  color: var(--ink);
  font-weight: 600;
}
span {
  color: var(--ink);
}
/* 바뀐 문서가 많아도 본문을 밀어내지 않게 3줄까지만 보이고 그 안에서 스크롤한다 */
ul {
  max-height: 84px;
  padding: 0;
  overflow-y: auto;
  list-style: none;
}
li {
  display: flex;
  gap: 12px;
}
li .link {
  flex: none;
  color: var(--ink);
}
li span {
  min-width: 0;
  overflow: hidden;
  color: var(--ink-2);
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
