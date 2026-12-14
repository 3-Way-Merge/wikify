import { createApp } from "vue";
import { createPinia } from "pinia";
import App from "./App.vue";
import router from "./router";
import { setUnauthorizedHandler } from "./api/client";
import "./styles/wikify.css";

// 토큰이 없거나 만료되면 로그인 화면으로 보낸다 (DEV_BYPASS_AUTH=true면 401이 나지 않는다)
setUnauthorizedHandler(() => {
  if (router.currentRoute.value.name !== "login") {
    router.push({ name: "login", query: { next: router.currentRoute.value.fullPath } });
  }
});

createApp(App).use(createPinia()).use(router).mount("#app");
