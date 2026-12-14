// API는 UTC ISO 8601로 주고, 화면에서만 KST로 바꾼다 (AGENTS.md §5).
const date = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul",
  year: "numeric",
  month: "long",
  day: "numeric",
});
const dateTime = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul",
  month: "long",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

export const formatDate = (iso) => (iso ? date.format(new Date(iso)) : "");
export const formatDateTime = (iso) => (iso ? dateTime.format(new Date(iso)) : "");
