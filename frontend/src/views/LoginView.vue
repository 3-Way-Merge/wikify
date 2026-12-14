<script setup>
// S01 로그인: Google OAuth 인가 화면으로 보낸다. 돌아오면 AuthCallbackView가 코드를 교환한다.
import { useRoute } from "vue-router";
import LoginCard from "@/components/LoginCard.vue";

const route = useRoute();
const clientId = import.meta.env.VITE_GOOGLE_OAUTH_CLIENT_ID;

function startGoogleLogin() {
  const state = crypto.randomUUID();
  // 콜백에서 state를 대조해 다른 사이트가 시작한 로그인 응답을 거른다 (CSRF)
  sessionStorage.setItem("wikify-oauth", JSON.stringify({ state, next: route.query.next }));
  const params = new URLSearchParams({
    client_id: clientId,
    redirect_uri: `${location.origin}/auth/google/callback`,
    response_type: "code",
    scope: "openid email profile",
    prompt: "select_account",
    state,
  });
  location.assign(`https://accounts.google.com/o/oauth2/v2/auth?${params}`);
}
</script>

<template>
  <LoginCard>
    <button v-if="clientId" type="button" class="google" @click="startGoogleLogin">
      Google로 계속하기
    </button>
    <template v-else>
      <p class="setup-note">
        Google 로그인이 설정되지 않았습니다.
        <code>.env</code>의 <code>VITE_GOOGLE_OAUTH_CLIENT_ID</code>를 채우면 켜집니다.
      </p>
      <RouterLink to="/wiki" class="demo-link">데모 모드로 들어가기</RouterLink>
    </template>
  </LoginCard>
</template>

<style scoped>
.google {
  width: 100%;
  min-height: 44px;
  color: #fff;
  background: var(--blue);
  font-size: 15px;
  font-weight: 650;
}
.google:hover {
  background: #23396f;
}
.setup-note {
  padding: 12px 14px;
  background: var(--paper);
  border-radius: var(--round);
  color: var(--muted);
  font-size: 13px;
  word-break: keep-all;
  overflow-wrap: anywhere;
}
.demo-link {
  display: inline-block;
  margin-top: 16px;
  font-size: 14px;
  font-weight: 650;
}
</style>
