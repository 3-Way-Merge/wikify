<script setup>
// 모든 화면(로그인 제외)의 틀: 좌측 레일(브랜드·메뉴·화면별 슬롯·계정) + 우측 작업 영역(툴바·본문).
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { BookOpen, FileInput, Library, ListChecks, LogOut, Rss, Settings } from "lucide-vue-next";
import { clearSession, currentUser } from "@/api/client";
import { isDesktop } from "@/desktop";
import DesktopSettings from "@/components/DesktopSettings.vue";
import { usePagesStore } from "@/stores/pages";

const router = useRouter();
const pages = usePagesStore();
const user = currentUser();
const name = computed(() => user?.name || user?.email || "데모 사용자");
const settingsDialog = ref(null);

const links = [
  { to: "/wiki", label: "위키", icon: BookOpen },
  { to: "/sources", label: "원문 등록", icon: FileInput },
  { to: "/proposals", label: "제안 검수", icon: ListChecks, badge: true },
  { to: "/topics", label: "관심 토픽", icon: Rss },
];

onMounted(() => {
  if (!pages.loaded) pages.load().catch(() => {});
});

function logout() {
  clearSession();
  router.push({ name: "login" });
}
</script>

<template>
  <div class="shell">
    <aside class="rail">
      <header class="brand-row">
        <span class="brand-mark" aria-hidden="true"><Library :size="22" /></span>
        <span class="brand">Wikify</span>
      </header>
      <nav class="app-nav" aria-label="주 메뉴">
        <RouterLink v-for="link in links" :key="link.to" :to="link.to">
          <component :is="link.icon" :size="16" />
          <span>{{ link.label }}</span>
          <small v-if="link.badge && pages.pendingTotal" class="badge">
            {{ pages.pendingTotal }}
          </small>
        </RouterLink>
      </nav>
      <div class="rail-slot"><slot name="rail" /></div>
      <footer class="account">
        <span class="avatar">{{ name.slice(0, 1) }}</span>
        <div>
          <b>{{ name }}</b>
          <small>개인 워크스페이스</small>
        </div>
        <button
          v-if="isDesktop"
          class="logout"
          type="button"
          aria-label="설정"
          @click="settingsDialog.open()"
        >
          <Settings :size="16" />
        </button>
        <button v-if="user" class="logout" aria-label="로그아웃" @click="logout">
          <LogOut :size="16" />
        </button>
      </footer>
    </aside>
    <div class="desk">
      <header class="toolbar">
        <div class="breadcrumbs"><slot name="crumbs" /></div>
        <div class="actions"><slot name="actions" /></div>
      </header>
      <slot />
    </div>
    <DesktopSettings v-if="isDesktop" ref="settingsDialog" />
  </div>
</template>

<style scoped>
.app-nav {
  display: grid;
  gap: 2px;
  padding: 4px 16px 0;
}
.app-nav a {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 8px 9px;
  border-radius: var(--round);
  color: var(--text);
  font-size: 14px;
  text-decoration: none;
}
.app-nav a:hover {
  background: var(--blue-wash);
}
.app-nav a.router-link-active {
  color: var(--blue);
  font-weight: 650;
}
.badge {
  margin-left: auto;
  min-width: 20px;
  padding: 0 6px;
  border-radius: 10px;
  background: var(--blue);
  color: #fff;
  font-size: 11px;
  line-height: 20px;
  text-align: center;
}
.rail-slot {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.account .logout {
  margin-left: auto;
  padding: 6px;
  color: var(--muted);
}
/* 좁은 화면에서는 레일이 상단 54px 띠가 되므로, 메뉴는 초안의 모바일 도구줄처럼 아래에 고정한다 */
@media (max-width: 920px) {
  .app-nav {
    position: fixed;
    inset: auto 0 0 0;
    z-index: 4;
    display: flex;
    justify-content: space-around;
    padding: 6px 8px calc(6px + env(safe-area-inset-bottom));
    background: var(--paper);
    border-top: 1px solid var(--line);
  }
  .app-nav a {
    position: relative;
    flex-direction: column;
    gap: 2px;
    padding: 4px 8px;
    font-size: 11px;
    white-space: nowrap;
  }
  .badge {
    position: absolute;
    top: 0;
    right: 2px;
    margin: 0;
    min-width: 16px;
    line-height: 16px;
    font-size: 10px;
  }
}
</style>
