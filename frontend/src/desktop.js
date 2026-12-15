// Tauri 데스크톱 WebView 밖(웹 개발 모드)에서는 전역이 없으므로 모든 분기의 기준이 된다.
export const isDesktop = Boolean(window.__TAURI_INTERNALS__);

export const invoke = (cmd, args) => window.__TAURI_INTERNALS__.invoke(cmd, args);

const BOOT_ERRORS = {
  DOCKER_MISSING: "Docker가 설치되어 있지 않습니다. Docker Desktop을 설치한 뒤 다시 시도하세요.",
  DOCKER_STOPPED: "Docker가 실행 중이 아닙니다. Docker Desktop을 켠 뒤 다시 시도하세요.",
  INFRA_FAILED:
    "PostgreSQL·Elasticsearch 컨테이너를 시작하지 못했습니다. Docker 상태를 확인한 뒤 다시 시도하세요.",
};

// #app 안에 부트 상태를 그리고 start_backend가 성공할 때까지 기다린다. 실패하면 다시 시도 버튼을 그린다.
// Vue를 올리기 전이라 DOM으로 직접 그린다. 모양은 wikify.css의 .gate가 맡는다.
export function bootDesktop() {
  const root = document.getElementById("app");
  const gate = document.createElement("main");
  gate.className = "gate";
  const wordmark = document.createElement("h1");
  wordmark.textContent = "Wikify";
  root.replaceChildren(gate);
  return new Promise((resolve) => {
    const attempt = () => {
      const status = document.createElement("p");
      status.setAttribute("role", "status");
      status.textContent = "로컬 엔진을 시작하는 중입니다…";
      gate.replaceChildren(wordmark, status);
      invoke("start_backend").then(resolve, (code) => {
        const alert = document.createElement("p");
        alert.setAttribute("role", "alert");
        alert.textContent =
          BOOT_ERRORS[code] || "로컬 엔진을 시작하지 못했습니다. 다시 시도하세요.";
        const retry = document.createElement("button");
        retry.type = "button";
        retry.className = "btn btn-outline";
        retry.textContent = "다시 시도";
        retry.addEventListener("click", attempt);
        gate.replaceChildren(wordmark, alert, retry);
      });
    };
    attempt();
  });
}
