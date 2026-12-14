<script setup>
// 로그인·콜백 화면이 함께 쓰는 가운데 카드 (AppShell 밖)
import { Library } from "lucide-vue-next";
</script>

<template>
  <main class="login-page">
    <section class="login-card" aria-labelledby="login-title">
      <header class="brand-row">
        <span class="brand-mark" aria-hidden="true"><Library :size="22" /></span>
        <h1 id="login-title" class="brand">Wikify</h1>
      </header>
      <p class="tagline">Notion 필기와 관심 문서를 출처가 달린 위키로 정리합니다.</p>
      <slot />
    </section>
  </main>
</template>

<style scoped>
.login-page {
  min-height: 100vh;
  min-height: 100dvh;
  display: grid;
  place-items: center;
  padding: 24px 16px;
}
.login-card {
  width: min(400px, 100%);
  padding: 34px 32px 30px;
  background: var(--rail);
  border: 1px solid var(--line);
  border-radius: 12px;
}
.brand-row {
  min-height: 0;
  padding: 0;
}
.tagline {
  margin: 14px 0 26px;
  color: var(--muted);
  font-size: 14px;
  word-break: keep-all;
}
</style>
