<script setup>
// S08 관심 토픽: 키워드·채널·제외 조건을 등록하고 지운다. 수집은 야간 DAG가 한다.
import { onMounted, ref } from "vue";
import { Rss, Trash2 } from "lucide-vue-next";
import { ApiError, api } from "@/api/client";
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

const texts = (v) => (typeof v === "string" ? [v] : Object.values(v ?? {}).flatMap(texts));

function errorText(e) {
  if (!(e instanceof ApiError)) return "서버에 연결할 수 없습니다. 잠시 후 다시 시도하세요.";
  // DRF 검증 오류는 message가 영어 기본 문구라 detail의 사유를 보여 준다
  if (e.code === "INVALID") return texts(e.detail).join(" ") || e.message;
  return e.message;
}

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
      <Rss :size="16" aria-hidden="true" />
      <strong>관심 토픽</strong>
    </template>

    <main class="reader">
      <section class="panel" aria-labelledby="topic-form-title">
        <header class="side-title">
          <Rss :size="20" aria-hidden="true" />
          <h2 id="topic-form-title">토픽 등록</h2>
        </header>
        <p class="lead">
          매일 오전 2시(KST)에 등록한 토픽으로 새 글을 모으고, 모은 글은 원문 목록에 들어갑니다.
        </p>
        <form @submit.prevent="create">
          <fieldset :disabled="saving">
            <label class="keyword">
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
            <label class="rules">
              <span>제외 조건 <span class="optional">(선택)</span></span>
              <input name="exclude_rules" placeholder="예: 단순 제품 홍보 기사 제외" />
            </label>
            <div class="submit-row">
              <button class="primary" type="submit">{{ saving ? "등록 중…" : "등록" }}</button>
            </div>
          </fieldset>
        </form>
        <p v-if="formError" class="save-error" role="alert">{{ formError }}</p>
      </section>

      <section class="panel" aria-labelledby="topic-list-title">
        <header class="side-title">
          <h2 id="topic-list-title">등록한 토픽</h2>
          <span v-if="listState === 'ok'" class="count">{{ topics.length }}건</span>
        </header>
        <p v-if="listState === 'loading'" class="empty">불러오는 중…</p>
        <p v-else-if="listState === 'error'" class="save-error">
          토픽 목록을 불러오지 못했습니다.
          <button type="button" @click="load">다시 시도</button>
        </p>
        <p v-else-if="!topics.length" class="empty">
          등록한 관심 토픽이 없습니다. 키워드와 채널을 추가하세요.
        </p>
        <p v-if="rowError" class="save-error" role="alert">{{ rowError }}</p>
        <ul v-if="topics.length" class="topic-list">
          <li v-for="topic in topics" :key="topic.id">
            <div class="topic-main">
              <b>{{ topic.keyword }}</b>
              <span class="channel">{{ CHANNEL_LABEL[topic.channel] ?? topic.channel }}</span>
              <small>
                <template v-if="topic.exclude_rules">제외: {{ topic.exclude_rules }} · </template>
                {{ formatDate(topic.created_at) }} 등록
              </small>
            </div>
            <div
              v-if="confirmId === topic.id"
              class="confirm"
              role="group"
              :aria-label="`${topic.keyword} 삭제 확인`"
            >
              <span>삭제할까요?</span>
              <button type="button" class="danger" :disabled="deleting" @click="remove(topic)">
                삭제
              </button>
              <button
                v-focus
                type="button"
                class="subtle"
                :disabled="deleting"
                @click="confirmId = ''"
              >
                취소
              </button>
            </div>
            <button
              v-else
              type="button"
              class="subtle icon"
              :aria-label="`${topic.keyword} 삭제`"
              @click="confirmId = topic.id"
            >
              <Trash2 :size="16" />
            </button>
          </li>
        </ul>
      </section>
    </main>
  </AppShell>
</template>

<style scoped>
.reader {
  display: grid;
  /* 넓은 표가 열을 키우지 않고 자기 안에서 가로 스크롤되게 한다 */
  grid-template-columns: minmax(0, 1fr);
  gap: 34px;
}
.panel + .panel {
  padding-top: 28px;
  border-top: 1px solid var(--line);
}
.lead {
  margin: -4px 0 16px;
  color: var(--muted);
  font-size: 13px;
}
fieldset {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(120px, 1fr);
  gap: 14px;
  margin: 0;
  padding: 0;
  border: 0;
  min-width: 0;
}
.rules {
  grid-column: 1 / -1;
}
label {
  display: grid;
  gap: 6px;
  font-size: 13px;
  font-weight: 600;
}
input,
select {
  width: 100%;
  padding: 9px 11px;
  border: 1px solid #d8dad8;
  border-radius: 7px;
  background: #fff;
  font: inherit;
  font-size: 14px;
  font-weight: 400;
}
input:focus-visible,
select:focus-visible {
  outline: 2px solid var(--blue);
  outline-offset: 0;
}
.optional {
  color: var(--muted);
  font-weight: 400;
}
.submit-row {
  grid-column: 1 / -1;
  display: flex;
  justify-content: flex-end;
}
.count {
  margin-left: auto;
  font-size: 13px;
  color: var(--muted);
}
.topic-list {
  list-style: none;
  padding: 0;
}
.topic-list li {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 4px;
  border-bottom: 1px solid var(--line);
}
.topic-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 10px;
}
.topic-main small {
  flex-basis: 100%;
  color: var(--muted);
  font-size: 12px;
}
.channel {
  padding: 1px 8px;
  border-radius: 10px;
  background: var(--note);
  font-size: 12px;
}
.confirm {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
}
.icon {
  padding: 7px;
  color: var(--muted);
}
.danger {
  padding: 6px 12px;
  font-size: 13px;
  font-weight: 650;
  color: #fff;
  background: #a2401e;
  border-radius: 7px;
}
.save-error button {
  display: inline;
  margin-left: 6px;
}
button:disabled {
  opacity: 0.6;
  cursor: progress;
}
@media (max-width: 600px) {
  fieldset {
    grid-template-columns: 1fr;
  }
}
</style>
