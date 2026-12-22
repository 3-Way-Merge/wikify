<script setup>
// S08 관심 토픽: 키워드·채널·제외 단어를 등록하고 지운다. [지금 수집]은 POST /api/topics/collect/ Job이다.
import { onMounted, onUnmounted, ref } from "vue";
import { api, errorText, waitForJob } from "@/api/client";
import { formatDate, formatDateTime } from "@/lib/format";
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
const listError = ref("");
const saving = ref(false);
const formError = ref("");
const confirmId = ref("");
const deleting = ref(false);
const rowError = ref("");
// RSS는 키워드를 이름으로 쓰고 피드 주소를 따로 받는다 (docs/SPEC.md §4.6)
const channel = ref(CHANNELS[0][0]);
const collecting = ref(false);
const collectNote = ref("");
const collectError = ref("");
// 마지막 수집의 토픽별 결과(topic_id → result_summary.topics 항목)
const lastRun = ref({});

// 화면을 떠나면 수집 Job 폴링을 멈춘다. 수집은 서버에서 계속된다
const leaving = new AbortController();
onUnmounted(() => leaving.abort());

// 인라인 삭제 확인이 열리면 지운 버튼 대신 [취소]로 포커스를 옮긴다
const vFocus = { mounted: (el) => el.focus() };

async function load() {
  try {
    // shortcut: 첫 페이지(50건)만 보인다. 토픽이 50건을 넘으면 next를 따라간다
    topics.value = (await api("/topics/")).results;
    listState.value = "ok";
  } catch (e) {
    listState.value = "error";
    listError.value = errorText(e);
  }
}

async function create(event) {
  const form = event.target;
  const body = Object.fromEntries(new FormData(form));
  body.keyword = body.keyword.trim();
  // 제외 조건은 선택이라 비었으면 보내지 않는다
  if (!body.exclude_rules.trim()) delete body.exclude_rules;
  if (body.feed_url !== undefined) body.feed_url = body.feed_url.trim();
  formError.value = "";
  if (topics.value.some((t) => t.keyword === body.keyword && t.channel === body.channel)) {
    formError.value = "이미 등록된 토픽입니다.";
    return;
  }
  saving.value = true;
  try {
    await api("/topics/", { method: "POST", body });
    form.reset();
    channel.value = CHANNELS[0][0];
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

const sum = (reports, key) => reports.reduce((total, r) => total + r[key], 0);

function collectText(summary) {
  const created = sum(summary.topics, "created");
  const updated = sum(summary.topics, "updated");
  const lines = [
    created + updated
      ? `새 글 ${created}건, 내용이 바뀐 글 ${updated}건을 원문 목록에 넣었습니다. 위키에 반영하려면 위키 화면에서 [Dreaming 실행]을 누르세요.`
      : "새 글이나 내용이 바뀐 글이 없습니다.",
  ];
  if (summary.topics_failed.length)
    lines.push(
      `토픽 ${summary.topics_failed.length}개는 가져오지 못했습니다. 아래 목록에서 확인하세요.`
    );
  if (summary.files.failed)
    lines.push(
      `.md 파일 ${summary.files.failed}건을 저장하지 못했습니다. 다음 수집 때 다시 씁니다.`
    );
  if (summary.files.modified)
    lines.push(`직접 고친 .md 파일 ${summary.files.modified}건은 덮어쓰지 않았습니다.`);
  return lines.join(" ");
}

function showRun(job) {
  lastRun.value = Object.fromEntries(job.result_summary.topics.map((r) => [r.topic_id, r]));
}

// 화면을 나갔다 와도 고장 난 토픽이 보이게 최근 작업에서 마지막 수집 결과를 찾는다
async function loadLastRun() {
  const jobs = await api("/jobs/");
  const last = jobs.find((j) => j.job_type === "topic" && j.status === "succeeded");
  if (last && !collecting.value) showRun(last);
}

async function collect() {
  collecting.value = true;
  collectNote.value = "";
  collectError.value = "";
  try {
    const accepted = await api("/topics/collect/", { method: "POST", body: {} });
    const job = await waitForJob(accepted.job_id, () => {}, leaving.signal);
    if (job.status === "failed") {
      collectError.value = "수집하지 못했습니다. 잠시 뒤 다시 시도하세요.";
      return;
    }
    showRun(job);
    collectNote.value = collectText(job.result_summary);
    await load();
  } catch (e) {
    if (e?.name !== "AbortError") collectError.value = errorText(e);
  } finally {
    collecting.value = false;
  }
}

onMounted(() => {
  load();
  loadLastRun().catch(() => {});
});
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
          등록한 토픽으로 arXiv·뉴스·RSS의 새 글을 모아 원문 목록에 넣고, 토픽 폴더에 .md 파일로도
          저장합니다. 이미 모은 글은 내용이 바뀌었을 때만 새 버전이 됩니다.
        </p>
        <div class="collect">
          <button
            type="button"
            class="btn"
            :disabled="collecting || listState !== 'ok' || !topics.length"
            @click="collect"
          >
            {{ collecting ? "수집 중…" : "지금 수집" }}
          </button>
          <p v-if="collecting" class="notice" role="status">피드를 읽는 중입니다.</p>
          <p v-else-if="collectNote" class="notice" role="status">{{ collectNote }}</p>
        </div>
        <p v-if="collectError" class="save-error" role="alert">{{ collectError }}</p>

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
            토픽 목록을 불러오지 못했습니다. {{ listError }}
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
                  <span v-if="topic.feed_url">{{ topic.feed_url }}</span>
                  <span v-if="topic.exclude_rules">제외: {{ topic.exclude_rules }}</span>
                  <span>{{ formatDate(topic.created_at) }} 등록</span>
                  <span>
                    {{
                      topic.last_collected_at
                        ? `${formatDateTime(topic.last_collected_at)} 수집`
                        : "아직 수집 전"
                    }}
                  </span>
                  <!-- feed_url 도입 전에 등록한 RSS 토픽은 고칠 API가 없어 다시 등록해야 한다 -->
                  <span v-if="topic.channel === 'rss' && !topic.feed_url" class="warn">
                    피드 주소가 없어 수집할 수 없음 · 지우고 피드 주소와 함께 다시 등록하세요
                  </span>
                  <span v-else-if="lastRun[topic.id]?.status === 'failed'" class="warn">
                    {{
                      topic.channel === "rss" &&
                      lastRun[topic.id].error_code === "INVALID_SOURCE_INPUT"
                        ? "피드로 읽을 수 없는 주소 · RSS 주소가 맞는지 확인하세요"
                        : "가져오지 못함 · 다음 수집 때 다시 시도합니다"
                    }}
                  </span>
                  <span v-else-if="lastRun[topic.id]?.capped" class="warn">
                    상한을 넘은 새 글 {{ lastRun[topic.id].capped }}건은 이번에 받지 않음
                  </span>
                  <span
                    v-else-if="lastRun[topic.id]?.possible_gap"
                    class="warn"
                    :title="`${formatDateTime(lastRun[topic.id].possible_gap.from)} ~ ${formatDateTime(lastRun[topic.id].possible_gap.to)}`"
                  >
                    피드가 짧아 빠진 글이 있을 수 있음
                  </span>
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
                {{ channel === "rss" ? "이름" : "키워드" }}
                <input
                  name="keyword"
                  required
                  maxlength="120"
                  :placeholder="
                    channel === 'rss' ? '예: 팀 기술 블로그' : '예: retrieval augmented generation'
                  "
                />
              </label>
              <label>
                채널
                <select v-model="channel" name="channel" required>
                  <option v-for="[value, label] in CHANNELS" :key="value" :value="value">
                    {{ label }}
                  </option>
                </select>
              </label>
              <label v-if="channel === 'rss'" class="feed">
                피드 주소
                <input
                  name="feed_url"
                  type="url"
                  required
                  maxlength="2048"
                  placeholder="https://example.com/feed.xml"
                />
              </label>
              <label>
                제외 단어 (선택, 쉼표로 구분)
                <input name="exclude_rules" placeholder="예: 광고, 채용" />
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
.topic-meta .warn {
  color: var(--danger);
}
.collect {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  margin-top: 16px;
}
.collect .notice {
  margin: 0;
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
/* RSS 피드 주소는 키워드·채널·제외 단어 줄 아래 한 줄을 쓴다 */
.form .feed {
  grid-row: 2;
  grid-column: 1 / 4;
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
  .form .feed {
    grid-row: auto;
    grid-column: auto;
  }
}
</style>
