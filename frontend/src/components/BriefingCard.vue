<script setup>
// S04 모닝 브리핑(S03 상단 바 아래의 한 줄 띠). 바뀐 문서를 누르면 open-page(wiki_page_id)를 올린다
import { computed, onMounted, ref } from "vue";
import { X } from "lucide-vue-next";
import { api } from "@/api/client";
import { formatDateTime } from "@/lib/format";

const emit = defineEmits(["open-page"]);

// 닫은 브리핑의 job_id. 다음 Dreaming이 끝나면 job_id가 바뀌어 다시 보인다
const DISMISSED_KEY = "wikify-briefing-dismissed";

const briefing = ref(null);
const dismissed = ref(sessionStorage.getItem(DISMISSED_KEY));
const visible = computed(() => briefing.value?.job_id && briefing.value.job_id !== dismissed.value);

onMounted(async () => {
  try {
    briefing.value = await api("/briefing/latest/");
  } catch {
    // 브리핑은 보조 정보라 불러오지 못하면 카드를 띄우지 않는다
  }
});

function close() {
  dismissed.value = briefing.value.job_id;
  sessionStorage.setItem(DISMISSED_KEY, dismissed.value);
}
</script>

<template>
  <section v-if="visible" class="briefing" aria-labelledby="briefing-title">
    <div>
      <p>
        <b id="briefing-title">모닝 브리핑</b>
        <time :datetime="briefing.finished_at">{{ formatDateTime(briefing.finished_at) }}</time>
        <span>
          원문 {{ briefing.result_summary.sources_read }}건을 읽어 문서
          {{ briefing.result_summary.pages_updated }}건을 보강하고 제안
          {{ briefing.result_summary.proposals_created }}건을 만들었습니다.
        </span>
        <RouterLink v-if="briefing.pending_proposal_count > 0" to="/proposals" class="link">
          승인 대기 {{ briefing.pending_proposal_count }}건 검수하기
        </RouterLink>
      </p>
      <ul v-if="briefing.updated_pages.length" aria-label="바뀐 문서">
        <li v-for="page in briefing.updated_pages" :key="page.wiki_page_id">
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
