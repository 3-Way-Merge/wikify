// Tauri 데스크톱 WebView 밖(웹 개발 모드)에서는 전역이 없으므로 모든 분기의 기준이 된다.
export const isDesktop = Boolean(window.__TAURI_INTERNALS__);

export const invoke = (cmd, args) => window.__TAURI_INTERNALS__.invoke(cmd, args);

// 첫 실행 안내를 마쳤거나 건너뛰었으면 "1". 원문이 이미 있는 설치본도 처음 확인할 때 "1"로 남긴다
export const ONBOARDED_KEY = "wikify-onboarded";

const el = (tag, props = {}) => Object.assign(document.createElement(tag), props);
const button = (textContent, onclick, className = "btn") =>
  Object.assign(el("button", { type: "button", className, textContent }), { onclick });

// 엔진이 뜨지 않아 Django가 없을 때도 셸(get_logs)이 가려 둔 로그 파일을 바로 읽어 보이고 복사한다.
// 클립보드는 클릭 처리 안에서 바로 써야 WebView가 허용하므로 로그를 미리 읽어 두고, 읽기 전에는 복사를 막는다.
function failureDetails(gate) {
  const log = el("pre", { tabIndex: 0, hidden: true, textContent: "로그를 읽는 중…" });
  Object.assign(log.style, {
    justifySelf: "stretch",
    maxHeight: "50vh",
    margin: 0,
    padding: "8px",
    overflow: "auto",
    background: "var(--inset)",
    font: "12px/1.5 var(--mono)",
    whiteSpace: "pre-wrap",
    overflowWrap: "anywhere",
  });
  const said = el("p");
  said.setAttribute("role", "status");
  let text = "";
  const show = () => {
    log.hidden = false;
    Object.assign(gate.style, { width: "min(720px, calc(100vw - 48px))", paddingTop: "10vh" });
  };
  const copy = button("로그 복사", () =>
    navigator.clipboard.writeText(text).then(
      () => (said.textContent = "로그를 복사했습니다."),
      () => {
        show();
        window.getSelection().selectAllChildren(log);
        said.textContent = "복사하지 못했습니다. 선택된 로그를 직접 복사하세요.";
      }
    )
  );
  copy.disabled = true;
  invoke("get_logs").then(
    ({ current }) => {
      text = current;
      log.textContent = current || "기록이 없습니다.";
      copy.disabled = !current;
    },
    () => (log.textContent = "로그 파일을 읽지 못했습니다.")
  );
  return { log, said, copy, show: button("로그 보기", show) };
}

// #app 안에 부트 상태를 그리고 start_backend가 성공할 때까지 기다린다. 실패하면 다시 시도·로그 버튼을 그린다.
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
        textContent: "처음 실행하면 임베딩 모델을 내려받느라 1분 넘게 걸릴 수 있습니다.",
      });
      gate.removeAttribute("style");
      gate.replaceChildren(mark, wordmark, progress, status, slow);
      invoke("start_backend")
        .then(() => invoke("get_settings"))
        .then(applyPreferences)
        .then(resolve, () => {
          const alert = el("p", {
            textContent: "로컬 엔진을 시작하지 못했습니다. 다시 시도하세요.",
          });
          alert.setAttribute("role", "alert");
          const { log, said, show, copy } = failureDetails(gate);
          const actions = el("div");
          Object.assign(actions.style, { display: "flex", flexWrap: "wrap", gap: "8px" });
          actions.append(button("다시 시도", attempt, "btn btn-outline"), show, copy);
          gate.replaceChildren(mark, wordmark, alert, actions, said, log);
        });
    };
    attempt();
  });
}

export let shortcuts = { search: "Mod+K", settings: "Mod+,", edit: "Mod+E" };
const media = window.matchMedia("(prefers-color-scheme: dark)");
let theme = "system";
function updateTheme() {
  document.documentElement.dataset.theme =
    theme === "system" ? (media.matches ? "dark" : "light") : theme;
}
media.addEventListener("change", updateTheme);
updateTheme();
export function applyPreferences(prefs) {
  theme = prefs.theme;
  shortcuts = prefs.shortcuts;
  updateTheme();
}
export const mac = /Mac|iPhone|iPad/.test(navigator.platform);
export function chord(event) {
  if (
    event.isComposing ||
    event.keyCode === 229 ||
    event.repeat ||
    event.altKey ||
    event.shiftKey ||
    (mac ? !event.metaKey || event.ctrlKey : !event.ctrlKey || event.metaKey)
  )
    return;
  const key = event.code === "Comma" ? "," : event.code?.match(/^(?:Key|Digit)([A-Z0-9])$/)?.[1];
  if (key) return "Mod+" + key;
}
