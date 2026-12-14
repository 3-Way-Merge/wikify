import { createApp } from "vue";
import { createPinia } from "pinia";
import App from "./App.vue";
import router from "./router";
import { setUnauthorizedHandler } from "./api/client";
import "./styles/wikify.css";

// 토큰이 없거나 만료되면 로그인 화면으로 보낸다 (DEV_BYPASS_AUTH=true면 401이 나지 않는다)
setUnauthorizedHandler(() => {
  // 로그인 콜백은 실패 문구를 직접 보여 주므로 옮기지 않는다
  if (!["login", "auth-callback"].includes(router.currentRoute.value.name)) {
    router.push({ name: "login", query: { next: router.currentRoute.value.fullPath } });
  }
});

createApp(App).use(createPinia()).use(router).mount("#app");
