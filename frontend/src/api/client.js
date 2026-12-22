// 백엔드 REST 호출 공용 함수. 필드명은 API 그대로(snake_case) 쓴다 (AGENTS.md §5).
const TOKEN_KEY = "wikify-token";
const USER_KEY = "wikify-user";
const POLL_MS = 2500;
const JOB_WAIT_MS = 2 * 60 * 60 * 1000; // backend/wiki/jobs.py RUNNING_ORPHAN_AFTER와 같은 값
// 데스크톱은 Rust 커스텀 프로토콜(wikify://localhost, Windows는 http://wikify.localhost) 프록시로 요청하고 Rust가 로컬 토큰을 붙인다.
const API_BASE = window.__TAURI_INTERNALS__
  ? window.__TAURI_INTERNALS__.convertFileSrc("api", "wikify")
  : "/api";

let onUnauthorized = () => {};

export class ApiError extends Error {
  constructor(status, body) {
    super(
      body?.message ||
        (status === 503
          ? "로컬 엔진이 멈췄습니다. 앱을 종료했다가 다시 켜세요. 원문과 위키는 그대로 있습니다."
          : `요청이 실패했습니다 (${status})`)
    );
    this.status = status;
    this.code = body?.error_code || "";
    this.detail = body?.detail || {};
  }
}

export function setUnauthorizedHandler(handler) {
  onUnauthorized = handler;
}

export function saveSession({ access_token, user }) {
  localStorage.setItem(TOKEN_KEY, access_token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function clearSession() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

export function currentUser() {
  try {
    return JSON.parse(localStorage.getItem(USER_KEY));
  } catch {
    return null;
  }
}

/**
 * `/api{path}`를 부르고 JSON 본문을 돌려준다. 2xx가 아니면 ApiError를 던진다.
 * body는 JSON으로, form(FormData)은 multipart로 보낸다.
 */
export async function api(path, { method = "GET", body, form } = {}) {
  const headers = { Accept: "application/json" };
  const token = localStorage.getItem(TOKEN_KEY);
  if (token) headers.Authorization = `Bearer ${token}`;
  let payload = form;
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  } else if (form && window.__TAURI_INTERNALS__) {
    // Windows WebView2는 커스텀 프로토콜로 가는 multipart에서 파일 바이트를 빼고 보낸다. 미리 바이트로 직렬화한다.
    const encoded = new Response(form);
    headers["Content-Type"] = encoded.headers.get("Content-Type");
    payload = await encoded.arrayBuffer();
  }
  const res = await fetch(`${API_BASE}${path}`, { method, headers, body: payload });
  const data = res.status === 204 ? null : await res.json().catch(() => null);
  if (res.status === 401) {
    clearSession();
    onUnauthorized();
  }
  if (!res.ok) throw new ApiError(res.status, data);
  return data;
}

/** 페이지네이션 목록을 `?page=1`부터 `next`가 없을 때까지 받아 results를 이어 붙인다. */
export async function apiAll(path) {
  const all = [];
  for (let page = 1; ; page++) {
    const data = await api(`${path}?page=${page}`);
    all.push(...data.results);
    if (!data.next) return all;
  }
}

const texts = (v) => (typeof v === "string" ? [v] : Object.values(v ?? {}).flatMap(texts));

/** 화면에 보일 오류 문구. DRF 검증 오류(INVALID)는 message가 영어 기본 문구라 detail의 사유를 쓴다. */
export function errorText(e) {
  if (!(e instanceof ApiError)) return "서버에 연결할 수 없습니다. 잠시 후 다시 시도하세요.";
  if (e.code === "INVALID") return texts(e.detail).join(" ") || e.message;
  return e.message;
}

/**
 * Job이 끝날 때까지 2.5초마다 조회한다. 상태가 바뀔 때마다 onUpdate(job)를 부른다.
 * signal이 abort되면(화면을 떠나면) 멈춘다. 상한 2시간은 서버가 버려진 Job으로 보는 기준과 같다.
 */
export async function waitForJob(jobId, onUpdate = () => {}, signal) {
  const deadline = Date.now() + JOB_WAIT_MS;
  for (;;) {
    signal?.throwIfAborted();
    const job = await api(`/jobs/${jobId}/`);
    onUpdate(job);
    if (job.status === "succeeded" || job.status === "failed") return job;
    if (Date.now() > deadline)
      throw new ApiError(0, {
        error_code: "JOB_TIMEOUT",
        message: "작업이 2시간 넘게 걸려 확인을 멈췄습니다. 화면을 새로 열어 확인하세요.",
      });
    await new Promise((resolve) => setTimeout(resolve, POLL_MS));
  }
}
