// Tauri 데스크톱 WebView 밖(웹 개발 모드)에서는 전역이 없으므로 모든 분기의 기준이 된다.
export const isDesktop = Boolean(window.__TAURI_INTERNALS__);

export const invoke = (cmd, args) => window.__TAURI_INTERNALS__.invoke(cmd, args);

// 첫 실행 안내를 마쳤거나 건너뛰었으면 "1". 원문이 이미 있는 설치본도 처음 확인할 때 "1"로 남긴다
export const ONBOARDED_KEY = "wikify-onboarded";

const BOOT_ERRORS = {
  DOCKER_MISSING: "Docker가 설치되어 있지 않습니다. Docker Desktop을 설치한 뒤 다시 시도하세요.",
  DOCKER_STOPPED: "Docker가 실행 중이 아닙니다. Docker Desktop을 켠 뒤 다시 시도하세요.",
  INFRA_FAILED:
    "PostgreSQL·Elasticsearch 컨테이너를 시작하지 못했습니다. Docker 상태를 확인한 뒤 다시 시도하세요.",
};

const el = (tag, props = {}) => Object.assign(document.createElement(tag), props);

// #app 안에 부트 상태를 그리고 start_backend가 성공할 때까지 기다린다. 실패하면 다시 시도 버튼을 그린다.
// Vue를 올리기 전이라 DOM으로 직접 그린다. 모양은 wikify.css의 .gate가 맡는다.
// 엔진은 단계별 진행을 알려 주지 않으므로 끝을 모르는 진행 막대만 보인다.
export function bootDesktop() {
  const root = document.getElementById("app");
  const gate = el("main", { className: "gate" });
  const mark = el("img", { className: "mark", src: "/app-icon.png", alt: "" });
  const wordmark = el("h1", { textContent: "Wikify" });
  root.replaceChildren(gate);
  return new Promise((resolve) => {
    const attempt = () => {
      const progress = el("div", { className: "progress" });
      progress.setAttribute("aria-hidden", "true");
      const status = el("p", { textContent: "로컬 엔진을 시작하는 중입니다…" });
      status.setAttribute("role", "status");
      const slow = el("p", {
        className: "slow",
        textContent: "처음 실행하거나 Docker 컨테이너를 켜는 중이면 1분 넘게 걸릴 수 있습니다.",
      });
      gate.replaceChildren(mark, wordmark, progress, status, slow);
      invoke("start_backend").then(resolve, (code) => {
        const alert = el("p", {
          textContent: BOOT_ERRORS[code] || "로컬 엔진을 시작하지 못했습니다. 다시 시도하세요.",
        });
        alert.setAttribute("role", "alert");
        const retry = el("button", {
          type: "button",
          className: "btn btn-outline",
          textContent: "다시 시도",
        });
        retry.addEventListener("click", attempt);
        gate.replaceChildren(mark, wordmark, alert, retry);
      });
    };
    attempt();
  });
}
