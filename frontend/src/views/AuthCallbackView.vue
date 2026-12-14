<script setup>
// Google이 돌려보낸 인가 코드를 백엔드 JWT로 바꾼다. 코드는 로그·URL에 남기지 않는다.
import { onMounted, ref } from "vue";
import { onBeforeRouteLeave, useRoute, useRouter } from "vue-router";
import { api, ApiError, clearSession, saveSession } from "@/api/client";
import LoginCard from "@/components/LoginCard.vue";

const route = useRoute();
const router = useRouter();
const error = ref("");

// 내부 경로만 허용한다: 외부 주소(//host, /\host)로 가는 open redirect와 로그인 화면 되돌이를 막는다
const safeNext = (path) =>
  typeof path === "string" && /^\/(?![/\\]|login|auth\/)/.test(path) ? path : "/wiki";

// shortcut: main.js의 401 처리기가 /login?next=…로 보내 아래 실패 문구를 가린다.
// 처리기가 auth-callback 화면을 건너뛰게 되면 이 줄을 지운다
onBeforeRouteLeave((to) => !(to.name === "login" && to.query.next));

onMounted(async () => {
  const { code, state, error: denied } = route.query;
  let saved = {};
  try {
    saved = JSON.parse(sessionStorage.getItem("wikify-oauth")) || {};
  } catch {
    // 저장값이 깨졌으면 state 불일치로 처리한다
  }
  sessionStorage.removeItem("wikify-oauth");
  // 코드가 주소창·방문 기록에 남지 않게 먼저 지운다
  await router.replace({ query: {} });

  if (denied || !code) {
    error.value = "Google 로그인을 완료하지 못했습니다. 다시 시도하세요.";
    return;
  }
  if (!state || state !== saved.state) {
    error.value = "로그인 요청을 확인할 수 없습니다. 다시 시도하세요.";
    return;
  }
  // 만료된 옛 토큰이 붙어 로그인 요청까지 401이 나지 않게 지운다
  clearSession();
  try {
    const session = await api("/auth/google/", {
      method: "POST",
      body: { code, redirect_uri: `${location.origin}/auth/google/callback` },
    });
    saveSession(session);
    router.replace(safeNext(saved.next));
  } catch (e) {
    if (e instanceof ApiError && e.status === 403) {
      error.value = "허용되지 않은 계정입니다. 등록된 Google 계정으로 로그인하세요.";
    } else if (e instanceof ApiError && e.status === 401) {
      error.value = "로그인에 실패했습니다. 다시 시도하세요.";
    } else {
      error.value =
        e instanceof ApiError ? e.message : "서버에 연결할 수 없습니다. 잠시 후 다시 시도하세요.";
    }
  }
});
</script>

<template>
  <LoginCard>
    <template v-if="error">
      <p class="login-error" role="alert">{{ error }}</p>
      <RouterLink to="/login" class="back">로그인 화면으로</RouterLink>
    </template>
    <p v-else class="checking" role="status">Google 계정을 확인하는 중…</p>
  </LoginCard>
</template>

<style scoped>
.login-error {
  padding: 12px 14px;
  background: #faeee8;
  border-radius: 7px;
  color: #883a1c;
  font-size: 14px;
  word-break: keep-all;
}
.back {
  display: inline-block;
  margin-top: 16px;
  font-size: 14px;
  font-weight: 650;
}
.checking {
  color: var(--muted);
  font-size: 14px;
}
</style>
