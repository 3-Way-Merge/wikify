import { createRouter, createWebHistory } from "vue-router";

// 화면 번호(S01~S09)는 docs/proposal/02-features-and-screens.md 기준
const routes = [
  { path: "/", redirect: "/wiki" },
  { path: "/login", name: "login", component: () => import("@/views/LoginView.vue") }, // S01
  {
    path: "/auth/google/callback",
    name: "auth-callback",
    component: () => import("@/views/AuthCallbackView.vue"),
  },
  { path: "/sources", name: "sources", component: () => import("@/views/SourcesView.vue") }, // S02
  // S03 워크스페이스(브리핑 카드 S04·챗봇 포함). slug가 없으면 첫 문서를 연다
  { path: "/wiki/:slug?", name: "wiki", component: () => import("@/views/WorkspaceView.vue") },
  // S06 버전 Diff·롤백 + S09 이슈 타임라인
  {
    path: "/wiki/:slug/history",
    name: "history",
    component: () => import("@/views/VersionsView.vue"),
  },
  { path: "/proposals", name: "proposals", component: () => import("@/views/ProposalsView.vue") }, // S05
  { path: "/topics", name: "topics", component: () => import("@/views/TopicsView.vue") }, // S08
];

export default createRouter({ history: createWebHistory(), routes });
