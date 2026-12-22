import { createApp } from "vue";
import { createPinia } from "pinia";
import App from "./App.vue";
import LogViewerPanel from "./components/LogViewerPanel.vue";
import router from "./router";
import { setUnauthorizedHandler } from "./api/client";
import { bootDesktop, isDesktop } from "./desktop";
import "./styles/wikify.css";

// 토큰이 없거나 만료되면 로그인 화면으로 보낸다 (DEV_BYPASS_AUTH=true면 401이 나지 않는다)
setUnauthorizedHandler(() => {
  // 로그인 콜백은 실패 문구를 직접 보여 주므로 옮기지 않는다
  if (!["login", "auth-callback"].includes(router.currentRoute.value.name)) {
    router.push({ name: "login", query: { next: router.currentRoute.value.fullPath } });
  }
});

// 로그 패널은 Rust가 읽은 파일을 보여 주므로 엔진이 뜨지 않은 부트 화면에서도 쓴다
const showLogs = (target) => createApp(LogViewerPanel).mount(target);

(isDesktop ? bootDesktop(showLogs) : Promise.resolve()).then(() => {
  document.getElementById("app").replaceChildren();
  createApp(App).use(createPinia()).use(router).mount("#app");
});
