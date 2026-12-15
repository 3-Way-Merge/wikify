<script setup>
// 로그인·콜백 화면이 함께 쓰는 틀 (AppShell 밖). 모양은 wikify.css의 .gate
</script>

<template>
  <main class="gate" aria-labelledby="login-title">
    <img class="mark" src="/app-icon.png" alt="" />
    <h1 id="login-title">Wikify</h1>
    <slot />
  </main>
</template>
