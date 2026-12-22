<script setup>
// Dreaming이 근거 원문 청크가 모두 지워져 숨긴 문서(고아)를 DB에서도 지울지 묻는다 (docs/SPEC.md §4.2-6).
// 폴링하지 않는다. AppShell이 앱을 열 때, 수동 Dreaming이 끝났을 때, 브리핑에서 누를 때 refresh()를 부른다.
import { ref } from "vue";
import { createTwoFilesPatch } from "diff";
import { html as diffHtml } from "diff2html";
import "diff2html/bundles/css/diff2html.min.css";
import { api, errorText } from "@/api/client";
import { formatDateTime } from "@/lib/format";
import { usePagesStore } from "@/stores/pages";

const pages = usePagesStore();
const dialog = ref(null);
const orphans = ref([]);
const busy = ref(false);
const error = ref("");
// 완전 삭제에서 빠진 문서만 남은 상태. 여기서 [숨김 유지]를 누르면 돌아온 복원 제안이 닫히므로 감춘다
const skipped = ref(false);

const withNewline = (text) => (text.endsWith("\n") ? text : `${text}\n`);
// 삭제 전 본문 → 빈 문서. diff2html은 줄 내용을 이스케이프하고 파일 이름도 고정 문구만 넘긴다
const removedDiff = (o) =>
  diffHtml(
    createTwoFilesPatch(`버전 ${o.before_version_no}`, "숨김", withNewline(o.before_body_md), ""),
    {
      outputFormat: "line-by-line",
      matching: "lines",
      drawFileList: false,
      wrapLines: true,
      maxLineLengthHighlight: 0,
    }
  );

/** 숨긴 고아 문서를 읽어 있으면 대화상자를 연다. 실패해도 화면을 막지 않는다.
 * 열려 있는 동안에는 목록을 바꾸지 않는다. 사용자가 본 문서만 결정 대상이 된다. */
async function refresh() {
  if (busy.value || dialog.value.open) return;
  try {
    const { results } = await api("/wiki/orphans/");
    orphans.value = results;
  } catch {
    return;
  }
  error.value = "";
  skipped.value = false;
  if (orphans.value.length) dialog.value.showModal();
}

async function decide(action) {
  busy.value = true;
  error.value = "";
  try {
    const { wiki_page_ids: done } = await api("/wiki/orphans/decision/", {
      method: "POST",
      body: { wiki_page_ids: orphans.value.map((o) => o.wiki_page_id), action },
    });
    // 창을 연 뒤 근거가 돌아온 문서는 서버가 지우지 않는다. 지운 줄 알고 닫지 않게 남겨서 알린다
    orphans.value = orphans.value.filter((o) => !done.includes(o.wiki_page_id));
    skipped.value = action === "purge" && orphans.value.length > 0;
    if (skipped.value)
      error.value =
        "남은 문서는 이 창을 연 뒤 원문 근거가 돌아왔거나 상태가 바뀌어 지우지 않았습니다. 제안 검수에서 복원 제안을 확인하세요.";
    else dialog.value.close();
    pages.load().catch(() => {});
  } catch (e) {
    // 409 JOB_IN_PROGRESS: 위키 작업이 끝난 뒤 다시 누르면 된다. 대화상자는 열어 둔다
    error.value = errorText(e);
  } finally {
    busy.value = false;
  }
}

defineExpose({ refresh });
</script>

<template>
  <dialog
    ref="dialog"
    class="dialog orphans"
    aria-labelledby="orphans-title"
    @cancel="busy && $event.preventDefault()"
  >
    <h2 id="orphans-title">
      근거가 사라진 문서 {{ orphans.length }}건을 숨겼습니다. 완전히 삭제할까요?
    </h2>
    <p class="lead">
      인용한 문단이 원문에서 모두 사라져 목록과 검색에서 뺐습니다. 되살리려면 [버전 기록 보기]에서
      이전 버전으로 되돌리세요. [숨김 유지]를 누르면 다시 묻지 않고, 이 문서를 다시 열 수 없습니다.
      [완전 삭제]를 누르면 모든 버전과 제안, 이 문서를 인용한 챗 기록까지 되돌릴 수 없게 지웁니다.
      원문 목록과 내 파일은 그대로입니다.
    </p>
    <section v-for="o in orphans" :key="o.wiki_page_id" class="orphan">
      <h3>{{ o.title }}</h3>
      <p class="meta">
        <span v-if="o.source_title">원문 「{{ o.source_title }}」</span>
        <time :datetime="o.hidden_at">{{ formatDateTime(o.hidden_at) }} 숨김</time>
        <!-- 로그인 화면 같은 일시 오류로 원문이 비었을 수 있다. 버전 기록에서 되돌릴 수 있다 -->
        <RouterLink
          class="link"
          :to="{ path: `/wiki/${o.slug}/history`, query: { page_id: o.wiki_page_id } }"
          @click="dialog.close()"
        >
          버전 기록 보기
        </RouterLink>
      </p>
      <!-- eslint-disable-next-line vue/no-v-html -- diff2html escapes diff line content -->
      <div class="diff" v-html="removedDiff(o)"></div>
    </section>
    <p v-if="error" class="save-error" role="alert">{{ error }}</p>
    <div class="actions">
      <button type="button" class="btn" :disabled="busy" @click="dialog.close()">
        다음에 다시 묻기
      </button>
      <template v-if="!skipped">
        <button type="button" class="btn" :disabled="busy" @click="decide('keep_hidden')">
          숨김 유지
        </button>
        <button type="button" class="btn btn-danger" :disabled="busy" @click="decide('purge')">
          {{ busy ? "처리 중…" : "완전 삭제" }}
        </button>
      </template>
    </div>
  </dialog>
</template>

<style scoped>
.orphans {
  width: min(720px, calc(100vw - 32px));
  max-height: 90vh;
  overflow: auto;
}
.lead,
.meta {
  color: var(--ink-2);
  word-break: keep-all;
  overflow-wrap: anywhere;
}
.lead {
  margin-top: 8px;
}
.orphan {
  margin-top: 24px;
}
.orphan h3 {
  font-size: 14px;
  font-weight: 600;
  overflow-wrap: anywhere;
}
.meta {
  display: flex;
  flex-wrap: wrap;
  gap: 0 12px;
  margin-top: 4px;
  font-size: 12px;
}
.diff {
  margin-top: 8px;
}
.save-error {
  margin-top: 16px;
}
.actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 24px;
}
</style>
