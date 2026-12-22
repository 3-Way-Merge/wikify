<script>
// AppShell은 화면마다 새로 그려진다. 앱을 열 때의 고아 문서 확인은 실행 중 한 번만 한다
let orphansChecked = false;
</script>

<script setup>
// 모든 화면(로그인 제외)의 틀: 접을 수 있는 사이드바(메뉴·화면별 슬롯·계정), 한 줄 상단 바, 본문, 필요할 때만 여는 우측 패널.
import { computed, onMounted, ref, nextTick, onBeforeUnmount, watch } from "vue";
import { useRouter } from "vue-router";
import {
  BookOpen,
  FileInput,
  ListChecks,
  LogOut,
  PanelLeft,
  PanelLeftClose,
  Rss,
  Settings,
} from "lucide-vue-next";
import { clearSession, currentUser } from "@/api/client";
import { isDesktop, shortcuts, chord } from "@/desktop";
import DesktopSettings from "@/components/DesktopSettings.vue";
import OrphanCleanupDialog from "@/components/OrphanCleanupDialog.vue";
import { usePagesStore } from "@/stores/pages";

// 우측 패널을 열지는 각 화면이 정한다. 내용은 #panel 슬롯에 넣는다
const props = defineProps({ panelOpen: { type: Boolean, default: false } });

const router = useRouter();
const pages = usePagesStore();
const user = currentUser();
const name = computed(() => user?.name || user?.email || "데모 사용자");
const settingsDialog = ref(null);
const orphanDialog = ref(null);

const links = [
  { to: "/wiki", label: "위키", icon: BookOpen },
  { to: "/sources", label: "원문", icon: FileInput },
  { to: "/proposals", label: "제안 검수", icon: ListChecks, badge: true },
  { to: "/topics", label: "관심 토픽", icon: Rss },
];

// 사이드바를 접은 상태는 화면을 옮겨도 유지한다
const SIDE_KEY = "wikify-sidebar";
const sidePinned = ref(
  router.currentRoute.value.query.search === "1" || localStorage.getItem(SIDE_KEY) !== "closed"
);
// 1100px보다 좁은 창에서 우측 패널을 열면 본문이 읽을 폭을 갖도록 사이드바를 잠시 접는다.
// 이때 연 사이드바는 본문 위에 뜨고, 사용자가 정해 둔 상태(sidePinned)는 바꾸지 않는다
const narrowQuery = window.matchMedia("(max-width: 1099px)");
const narrow = ref(narrowQuery.matches);
const onWidth = (e) => (narrow.value = e.matches);
onMounted(() => narrowQuery.addEventListener("change", onWidth));
onBeforeUnmount(() => narrowQuery.removeEventListener("change", onWidth));
const folded = computed(() => narrow.value && props.panelOpen);
const drawerOpen = ref(false);
watch([folded, () => router.currentRoute.value.path], () => (drawerOpen.value = false));
const sideOpen = computed({
  get: () => (folded.value ? drawerOpen.value : sidePinned.value),
  set: (open) => ((folded.value ? drawerOpen : sidePinned).value = open),
});
function toggleSide() {
  sideOpen.value = !sideOpen.value;
  if (!folded.value) localStorage.setItem(SIDE_KEY, sideOpen.value ? "open" : "closed");
}

onMounted(() => {
  if (!pages.loaded) pages.load().catch(() => {});
});

// Dreaming이 근거를 잃어 숨긴 문서를 앱을 열 때, 수동 Dreaming이 끝났을 때, 브리핑에서 누를 때 묻는다 (폴링 없음)
const checkOrphans = () => orphanDialog.value.refresh();
onMounted(() => {
  if (!orphansChecked) {
    orphansChecked = true;
    checkOrphans();
  }
  window.addEventListener("wikify:dreaming-finished", checkOrphans);
  window.addEventListener("wikify:review-orphans", checkOrphans);
});
onBeforeUnmount(() => {
  window.removeEventListener("wikify:dreaming-finished", checkOrphans);
  window.removeEventListener("wikify:review-orphans", checkOrphans);
});

// "/"는 위키 화면에서만 검색창으로 간다. 한글 조합 중에는 가로채지 않는다
const isSlash = (e) =>
  e.key === "/" &&
  !(e.repeat || e.isComposing || e.keyCode === 229 || e.metaKey || e.ctrlKey || e.altKey);

async function shortcut(e) {
  if (
    e.defaultPrevented ||
    e.target.closest?.("input, textarea, select, [contenteditable], .cm-editor") ||
    document.querySelector("dialog[open]")
  )
    return;
  const key = chord(e);
  const search = document.querySelector(".library input");
  if (key === shortcuts.search || (search && isSlash(e))) {
    e.preventDefault();
    if (!search) {
      await router.push({ name: "wiki", query: { search: "1" } });
      return;
    }
    sideOpen.value = true;
    await nextTick();
    search.focus();
  } else if (key === shortcuts.settings && isDesktop) {
    e.preventDefault();
    settingsDialog.value.open();
  } else if (key === shortcuts.edit) {
    const edit = document.querySelector('[data-action="edit"]');
    if (edit) {
      e.preventDefault();
      edit.click();
    }
  }
}
onMounted(() => document.addEventListener("keydown", shortcut));
onBeforeUnmount(() => document.removeEventListener("keydown", shortcut));

function logout() {
  clearSession();
  router.push({ name: "login" });
}
</script>

<template>
  <div class="shell" :class="{ folded, 'side-closed': !sideOpen, 'panel-open': panelOpen }">
    <aside class="sidebar">
      <div class="sidebar-body" @click="$event.target.closest('.nav-row') && (drawerOpen = false)">
        <header class="side-head">
          <span class="wordmark">Wikify</span>
          <button type="button" class="btn btn-icon" aria-label="사이드바 닫기" @click="toggleSide">
            <PanelLeftClose :size="16" />
          </button>
        </header>
        <nav class="app-nav" aria-label="주 메뉴">
          <RouterLink v-for="link in links" :key="link.to" :to="link.to" class="nav-row">
            <component :is="link.icon" :size="16" aria-hidden="true" />
            <span>{{ link.label }}</span>
            <small v-if="link.badge && pages.pendingTotal" class="count">
              <span class="sr-only">승인 대기</span>{{ pages.pendingTotal }}
            </small>
          </RouterLink>
        </nav>
        <div class="side-slot"><slot name="rail" /></div>
        <footer class="account">
          <span>{{ name }}</span>
          <button
            v-if="isDesktop"
            type="button"
            class="btn btn-icon"
            aria-label="설정"
            @click="settingsDialog.open()"
          >
            <Settings :size="16" />
          </button>
          <button
            v-if="user"
            type="button"
            class="btn btn-icon"
            aria-label="로그아웃"
            @click="logout"
          >
            <LogOut :size="16" />
          </button>
        </footer>
      </div>
    </aside>
    <button type="button" class="scrim" aria-label="사이드바 닫기" @click="toggleSide"></button>

    <header class="topbar">
      <button
        v-if="!sideOpen"
        type="button"
        class="btn btn-icon"
        aria-label="사이드바 열기"
        @click="toggleSide"
      >
        <PanelLeft :size="16" />
      </button>
      <nav class="crumbs" aria-label="현재 위치"><slot name="crumbs" /></nav>
      <div class="actions"><slot name="actions" /></div>
    </header>

    <div class="main"><slot /></div>
    <aside class="panel">
      <div class="panel-body"><slot name="panel" /></div>
    </aside>

    <DesktopSettings v-if="isDesktop" ref="settingsDialog" />
    <OrphanCleanupDialog ref="orphanDialog" />
  </div>
</template>
