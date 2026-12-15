import { defineStore } from "pinia";
import { apiAll } from "@/api/client";

// 위키 문서 목록. 좌측 목록·승인 대기 배지·[[slug|제목]] 링크 해석이 함께 쓴다.
export const usePagesStore = defineStore("pages", {
  state: () => ({ pages: [], loaded: false }),
  getters: {
    bySlug: (state) => Object.fromEntries(state.pages.map((p) => [p.slug, p])),
    pendingTotal: (state) => state.pages.reduce((n, p) => n + p.pending_proposal_count, 0),
  },
  actions: {
    async load() {
      this.pages = await apiAll("/wiki/pages/");
      this.loaded = true;
    },
  },
});
