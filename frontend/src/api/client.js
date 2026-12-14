// 백엔드 REST 호출 공용 함수. 필드명은 API 그대로(snake_case) 쓴다 (AGENTS.md §5).
const TOKEN_KEY = "wikify-token";
const USER_KEY = "wikify-user";
const POLL_MS = 2500;

let onUnauthorized = () => {};

export class ApiError extends Error {
  constructor(status, body) {
    super(body?.message || `요청이 실패했습니다 (${status})`);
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
  }
  const res = await fetch(`/api${path}`, { method, headers, body: payload });
  const data = res.status === 204 ? null : await res.json().catch(() => null);
  if (res.status === 401) {
    clearSession();
    onUnauthorized();
  }
  if (!res.ok) throw new ApiError(res.status, data);
  return data;
}

/** Job이 끝날 때까지 2.5초마다 조회한다. 상태가 바뀔 때마다 onUpdate(job)를 부른다. */
export async function waitForJob(jobId, onUpdate = () => {}) {
  for (;;) {
    const job = await api(`/jobs/${jobId}/`);
    onUpdate(job);
    if (job.status === "succeeded" || job.status === "failed") return job;
    await new Promise((resolve) => setTimeout(resolve, POLL_MS));
  }
}
