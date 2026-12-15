<script setup>
// S08 관심 토픽: 키워드·채널·제외 조건을 등록하고 지운다. 수집은 야간 DAG가 한다.
import { onMounted, ref } from "vue";
import { api, errorText } from "@/api/client";
import { formatDate } from "@/lib/format";
import AppShell from "@/components/AppShell.vue";

// backend/collector/models.py Topic.Channel
const CHANNELS = [
  ["rss", "RSS"],
  ["arxiv", "arXiv"],
  ["news", "뉴스"],
];
const CHANNEL_LABEL = Object.fromEntries(CHANNELS);

const topics = ref([]);
const listState = ref("loading"); // loading | ok | error
const saving = ref(false);
const formError = ref("");
const confirmId = ref("");
const deleting = ref(false);
const rowError = ref("");

// 인라인 삭제 확인이 열리면 지운 버튼 대신 [취소]로 포커스를 옮긴다
const vFocus = { mounted: (el) => el.focus() };

async function load() {
  try {
    // shortcut: 첫 페이지(50건)만 보인다. 토픽이 50건을 넘으면 next를 따라간다
    topics.value = (await api("/topics/")).results;
    listState.value = "ok";
  } catch {
    listState.value = "error";
  }
}

async function create(event) {
  const form = event.target;
  const body = Object.fromEntries(new FormData(form));
  body.keyword = body.keyword.trim();
  // 제외 조건은 선택이라 비었으면 보내지 않는다
  if (!body.exclude_rules.trim()) delete body.exclude_rules;
  formError.value = "";
  if (topics.value.some((t) => t.keyword === body.keyword && t.channel === body.channel)) {
    formError.value = "이미 등록된 토픽입니다.";
    return;
  }
  saving.value = true;
  try {
    await api("/topics/", { method: "POST", body });
    form.reset();
    await load();
  } catch (e) {
    formError.value = errorText(e);
  } finally {
    saving.value = false;
  }
}

async function remove(topic) {
  deleting.value = true;
  rowError.value = "";
  try {
    await api(`/topics/${topic.id}/`, { method: "DELETE" });
    topics.value = topics.value.filter((t) => t.id !== topic.id);
    confirmId.value = "";
  } catch (e) {
    rowError.value = errorText(e);
  } finally {
    deleting.value = false;
  }
}

onMounted(load);
</script>

<template>
  <AppShell>
    <template #crumbs>
      <strong>관심 토픽</strong>
    </template>

    <main class="page">
      <div class="doc">
        <h1 class="doc-title">관심 토픽</h1>
        <p class="doc-meta">
          매일 오전 2시(KST)에 등록한 토픽으로 새 글을 모으고, 모은 글은 원문 목록에 들어갑니다.
        </p>

        <section class="topics" aria-labelledby="topic-list-title">
          <h2 id="topic-list-title" class="sr-only">등록한 토픽</h2>
          <template v-if="listState === 'loading'">
            <p class="sr-only" role="status">토픽 목록을 불러오는 중입니다.</p>
            <ul class="topic-list skeleton" aria-hidden="true">
              <li v-for="w in [24, 32]" :key="w">
                <!-- 실제 줄의 마지막 칸(삭제 버튼)에 주는 음수 여백을 받지 않게 한다 -->
                <div class="topic-main" style="margin: 0">
                  <i :style="{ width: `${w}%` }"></i>
                  <p class="topic-meta"><i style="width: 160px"></i></p>
                </div>
              </li>
            </ul>
          </template>
          <p v-else-if="listState === 'error'" class="save-error" role="alert">
            토픽 목록을 불러오지 못했습니다.
            <button type="button" class="link" @click="load">다시 시도</button>
          </p>
          <p v-else-if="!topics.length" class="empty">등록한 관심 토픽이 없습니다.</p>
          <p v-if="rowError" class="save-error" role="alert">{{ rowError }}</p>
          <ul v-if="topics.length" class="topic-list">
            <li v-for="topic in topics" :key="topic.id">
              <div class="topic-main">
                <b>{{ topic.keyword }}</b>
                <p class="topic-meta">
                  <span>{{ CHANNEL_LABEL[topic.channel] ?? topic.channel }}</span>
                  <span v-if="topic.exclude_rules">제외: {{ topic.exclude_rules }}</span>
                  <span>{{ formatDate(topic.created_at) }} 등록</span>
                </p>
              </div>
              <div
                v-if="confirmId === topic.id"
                class="confirm"
                role="group"
                :aria-label="`${topic.keyword} 삭제 확인`"
              >
                <span>삭제할까요?</span>
                <button
                  type="button"
                  class="btn btn-danger"
                  :disabled="deleting"
                  @click="remove(topic)"
                >
                  삭제
                </button>
                <button
                  v-focus
                  type="button"
                  class="btn"
                  :disabled="deleting"
                  @click="confirmId = ''"
                >
                  취소
                </button>
              </div>
              <button
                v-else
                type="button"
                class="btn remove"
                :aria-label="`${topic.keyword} 삭제`"
                @click="confirmId = topic.id"
              >
                삭제
              </button>
            </li>
          </ul>
        </section>

        <section class="add" aria-labelledby="topic-form-title">
          <h2 id="topic-form-title" class="sr-only">토픽 등록</h2>
          <form class="form" @submit.prevent="create">
            <fieldset :disabled="saving">
              <label>
                키워드
                <input
                  name="keyword"
                  required
                  maxlength="120"
                  placeholder="예: retrieval augmented generation"
                />
              </label>
              <label>
                채널
                <select name="channel" required>
                  <option v-for="[value, label] in CHANNELS" :key="value" :value="value">
                    {{ label }}
                  </option>
                </select>
              </label>
              <label>
                제외 조건 (선택)
                <input name="exclude_rules" placeholder="예: 단순 제품 홍보 기사 제외" />
              </label>
              <div class="form-actions">
                <button class="btn btn-primary" type="submit">
                  {{ saving ? "등록 중…" : "등록" }}
                </button>
              </div>
            </fieldset>
          </form>
          <p v-if="formError" class="save-error" role="alert">{{ formError }}</p>
        </section>
      </div>
    </main>
  </AppShell>
</template>

<style scoped>
.topics {
  display: grid;
  gap: 16px;
  margin-top: 32px;
}
.topic-list {
  padding: 0;
  border-top: 1px solid var(--hairline);
  list-style: none;
}
.topic-list li {
  display: flex;
  align-items: flex-start;
  gap: 16px;
  padding: 8px 0;
  border-bottom: 1px solid var(--hairline);
}
/* 버튼을 키워드 줄 가운데에 두고, 글자 끝을 구분선 끝에 맞춘다 */
.topic-list li > :last-child {
  margin: -4px -8px 0 0;
}
.topic-main {
  flex: 1;
  min-width: 0;
  word-break: keep-all;
  overflow-wrap: anywhere;
}
.topic-main b {
  font-weight: 500;
}
.topic-meta {
  color: var(--ink-2);
  font-size: 12px;
  line-height: 16px;
  font-variant-numeric: tabular-nums;
}
.topic-meta span {
  margin-right: 12px;
}
.confirm {
  display: flex;
  flex: none;
  align-items: center;
  gap: 4px;
}
.confirm span {
  margin-right: 4px;
}
.remove {
  color: var(--ink-2);
}
.remove:hover {
  color: var(--ink);
}
.add {
  margin-top: 32px;
}
/* 키워드·채널·제외 조건·등록을 한 줄에 놓는다 */
.form fieldset {
  grid-template-columns: minmax(0, 1fr) 96px minmax(0, 1fr) auto;
  gap: 8px;
}
.form-actions {
  align-self: end;
}
.form-actions .btn {
  height: 32px;
}
.add .save-error {
  margin-top: 16px;
}
@media (max-width: 600px) {
  .form fieldset {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
