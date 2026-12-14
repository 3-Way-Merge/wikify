<script setup>
// S04 모닝 브리핑 카드(S03 본문 위). 바뀐 문서를 누르면 open-page(wiki_page_id)를 올린다
import { computed, onMounted, ref } from "vue";
import { ArrowRight, Sunrise, X } from "lucide-vue-next";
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
    <header>
      <Sunrise :size="17" aria-hidden="true" />
      <h2 id="briefing-title">모닝 브리핑</h2>
      <time :datetime="briefing.finished_at">{{ formatDateTime(briefing.finished_at) }}</time>
      <button type="button" class="close" aria-label="브리핑 닫기" @click="close">
        <X :size="16" />
      </button>
    </header>
    <dl class="stats">
      <div>
        <dt>읽은 원문</dt>
        <dd>{{ briefing.result_summary.sources_read }}</dd>
      </div>
      <div>
        <dt>자동 보강</dt>
        <dd>{{ briefing.result_summary.pages_updated }}</dd>
      </div>
      <div>
        <dt>새 제안</dt>
        <dd>{{ briefing.result_summary.proposals_created }}</dd>
      </div>
    </dl>
    <ul v-if="briefing.updated_pages.length" class="changes" aria-label="바뀐 문서">
      <li v-for="page in briefing.updated_pages" :key="page.wiki_page_id">
        <button type="button" @click="emit('open-page', page.wiki_page_id)">
          {{ page.title }}
        </button>
        <p>{{ page.change_summary }}</p>
      </li>
    </ul>
    <RouterLink v-if="briefing.pending_proposal_count > 0" to="/proposals" class="review">
      승인 대기 {{ briefing.pending_proposal_count }}건 검수하기
      <ArrowRight :size="14" aria-hidden="true" />
    </RouterLink>
  </section>
</template>

<style scoped>
.briefing {
  margin-bottom: 24px;
  padding: 16px 18px 14px;
  border: 1px solid var(--blue-wash);
  border-radius: 10px;
  background: #f2f5fa;
}
header {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--blue);
}
h2 {
  font-size: 15px;
  letter-spacing: -0.02em;
  color: var(--ink);
}
time {
  color: var(--muted);
  font-size: 12px;
}
.close {
  margin-left: auto;
  padding: 5px;
  border-radius: 6px;
  color: var(--muted);
  display: grid;
}
.close:hover {
  background: var(--blue-wash);
  color: var(--ink);
}
.stats {
  display: flex;
  gap: 28px;
  margin: 12px 0 0;
}
.stats dt {
  color: var(--muted);
  font-size: 12px;
}
.stats dd {
  margin: 0;
  color: var(--ink);
  font:
    650 22px/1.2 system-ui,
    sans-serif;
  font-variant-numeric: tabular-nums;
}
.changes {
  list-style: none;
  margin: 12px 0 0;
  padding: 10px 0 0;
  border-top: 1px solid var(--blue-wash);
  display: grid;
  gap: 8px;
}
.changes button {
  padding: 0;
  color: var(--blue);
  font-size: 14px;
  font-weight: 650;
  text-align: left;
}
.changes button:hover {
  text-decoration: underline;
  text-underline-offset: 3px;
}
.changes p {
  color: var(--text);
  font-size: 13px;
  line-height: 1.6;
  word-break: keep-all;
  overflow-wrap: anywhere;
}
.review {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-top: 12px;
  color: var(--blue);
  font-size: 13px;
  font-weight: 650;
}
</style>
