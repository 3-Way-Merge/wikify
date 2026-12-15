import { createRouter, createWebHistory, START_LOCATION } from "vue-router";
import { api } from "@/api/client";
import { isDesktop, ONBOARDED_KEY } from "@/desktop";

// 화면 번호(S01~S09)는 docs/proposal/02-features-and-screens.md 기준
const routes = [
  { path: "/", redirect: "/wiki" },
  { path: "/login", name: "login", component: () => import("@/views/LoginView.vue") }, // S01
  {
    path: "/auth/google/callback",
    name: "auth-callback",
    component: () => import("@/views/AuthCallbackView.vue"),
  },
  // 데스크톱 첫 실행 안내: 첫 원문(Notion 페이지·Markdown 폴더)을 가져온다
  { path: "/welcome", name: "welcome", component: () => import("@/views/OnboardingView.vue") },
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

const router = createRouter({ history: createWebHistory(), routes });

// 데스크톱 앱을 처음 열었을 때 원문이 하나도 없으면 첫 실행 안내로 보낸다. 앱을 켤 때 한 번만 본다
router.beforeEach(async (to, from) => {
  if (from !== START_LOCATION || !isDesktop || to.name === "welcome") return;
  if (localStorage.getItem(ONBOARDED_KEY)) return;
  try {
    const { results } = await api("/sources/?page=1");
    if (!results.length) return { name: "welcome" };
    localStorage.setItem(ONBOARDED_KEY, "1");
  } catch {
    // 목록을 못 읽으면 안내 없이 평소 화면을 연다
  }
});

export default router;
