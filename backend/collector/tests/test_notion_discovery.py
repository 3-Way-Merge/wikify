"""Notion 하위 페이지 미리보기·선택 수집 평가 하네스 (#71·#73).

결정적인 합성 워크스페이스를 모의 Notion API(고정 버전 2022-06-28 응답 형태)와 가짜 시계로 돌려
기대한 페이지 집합과 실제로 찾은 페이지를 비교한다. 실제로 잠들지 않으며, 시간은 요청 지연과
공용 요청 간격(0.38초)·Retry-After만큼만 흐른다. 공개 API(`POST /api/sources/notion/preview/`,
`POST /api/sources/notion/`)만 부르고 화면처럼 `next_cursor`를 따라가므로 탐색 알고리즘이 바뀌어도
같은 픽스처로 잰다.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from uuid import UUID

import httpx
import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import include, path
from django.utils import timezone
from rest_framework.test import APIClient

from collector import services
from collector.ingest import notion
from collector.models import SourceChunk, SourceDocument, SourceVersion
from wiki.models import Job

urlpatterns = [path("api/", include("collector.urls"))]

TOKEN = "ntn_discovery_harness_token_never_leak_0001"
EDITED = "2026-12-01T00:00:00.000Z"
LATENCY = 0.3  # 모의 응답 지연(초). 실제 Notion 응답은 대개 0.2~0.5초다.
CURSOR_BASE = 1 << 120  # 모의 start_cursor도 실제처럼 UUID 모양으로 만든다
MAX_PREVIEW_REQUESTS = 200  # 이어 찾기가 끝나지 않으면(진전 없음) 여기서 끊고 실패로 센다
WRITE_VERBS = ("INSERT", "UPDATE", "DELETE", "REPLACE", "CREATE", "DROP", "ALTER")
PREVIEW = "/api/sources/notion/preview/"
COLLECT = "/api/sources/notion/"
REPORTED = "Notion API 요청 제한 시간을 초과했습니다."  # 사용자가 본 오류 문구


class Tree:
    """합성 Notion 워크스페이스. `containers`: 페이지·블록 id → 자식 블록, `databases`: DB → 행."""

    def __init__(self) -> None:
        self.count = 0
        self.titles: dict[str, str] = {}
        self.pages: set[str] = set()
        self.containers: dict[str, list[dict]] = {}
        self.databases: dict[str, dict] = {}

    def _id(self) -> str:
        self.count += 1
        return str(UUID(int=self.count))

    def page(self, *blocks: dict, title: str | None = None) -> str:
        pid = self._id()
        self.pages.add(pid)
        self.titles[pid] = title or f"페이지 {self.count}"
        self.containers[pid] = list(blocks)
        return pid

    def child(self, pid: str) -> dict:
        return {
            "object": "block",
            "id": pid,
            "type": "child_page",
            "has_children": bool(self.containers[pid]),
            "last_edited_time": EDITED,
            "child_page": {"title": self.titles[pid]},
        }

    def para(self, text: str = "본문") -> dict:
        return {
            "object": "block",
            "id": self._id(),
            "type": "paragraph",
            "has_children": False,
            "paragraph": {"rich_text": [{"plain_text": text}]},
        }

    def toggle(self, *blocks: dict) -> dict:
        bid = self._id()
        self.containers[bid] = list(blocks)
        return {
            "object": "block",
            "id": bid,
            "type": "toggle",
            "has_children": True,
            "toggle": {"rich_text": [{"plain_text": "접기"}]},
        }

    def table(self, rows: int) -> dict:
        bid = self._id()
        cells = [[{"plain_text": "키"}], [{"plain_text": "값"}]]
        self.containers[bid] = [
            {
                "object": "block",
                "id": self._id(),
                "type": "table_row",
                "has_children": False,
                "table_row": {"cells": cells},
            }
            for _ in range(rows)
        ]
        return {
            "object": "block",
            "id": bid,
            "type": "table",
            "has_children": True,
            "table": {"table_width": 2, "has_column_header": False},
        }

    def synced_origin(self, *blocks: dict) -> tuple[dict, str]:
        bid = self._id()
        self.containers[bid] = list(blocks)
        origin = {
            "object": "block",
            "id": bid,
            "type": "synced_block",
            "has_children": True,
            "synced_block": {"synced_from": None},
        }
        return origin, bid

    def synced_ref(self, origin_id: str) -> dict:
        return {
            "object": "block",
            "id": self._id(),
            "type": "synced_block",
            "has_children": True,
            "synced_block": {"synced_from": {"type": "block_id", "block_id": origin_id}},
        }

    def database(self, rows: list[str], *, linked: bool = False, title: str = "DB") -> str:
        did = self._id()
        self.databases[did] = {"rows": rows, "linked": linked, "title": title}
        return did

    def db_block(self, did: str) -> dict:
        return {
            "object": "block",
            "id": did,
            "type": "child_database",
            "has_children": False,
            "child_database": {"title": self.databases[did]["title"]},
        }

    # --- 기대값: 구현과 무관하게 모델을 직접 걸어 계산한다 ---
    def _child_pages(self, container_id: str):
        for block in self.containers.get(container_id, []):
            kind = block["type"]
            if kind == "child_page":
                yield block["id"]
            elif kind == "child_database":
                db = self.databases[block["id"]]
                if not db["linked"]:  # 링크된 DB 뷰는 query가 거부된다(SPEC: 제외)
                    yield from db["rows"]
            elif kind == "synced_block":
                origin = (block["synced_block"].get("synced_from") or {}).get("block_id")
                yield from self._child_pages(origin or block["id"])
            elif kind != "table" and block["has_children"]:  # 표 안에는 페이지가 없다
                yield from self._child_pages(block["id"])

    def expected(self, root: str, max_depth: int = 3) -> set[str]:
        depth = {root: 0}
        order = [root]
        for pid in order:
            if depth[pid] >= max_depth:
                continue
            kids = self.databases[pid]["rows"] if pid in self.databases else self._child_pages(pid)
            for kid in kids:
                if kid not in depth:
                    depth[kid] = depth[pid] + 1
                    order.append(kid)
        return {UUID(p).hex for p in depth}


def _cursor(offset: int) -> str:
    return str(UUID(int=CURSOR_BASE + offset))


def _offset(cursor: str | None) -> int:
    return 0 if cursor is None else UUID(cursor).int - CURSOR_BASE


def _listing(items: list[dict], cursor: str | None, page_size: int) -> dict:
    assert 1 <= page_size <= 100, "Notion page_size 상한은 100"
    start = _offset(cursor)
    end = start + page_size
    more = end < len(items)
    return {
        "object": "list",
        "results": items[start:end],
        "has_more": more,
        "next_cursor": _cursor(end) if more else None,
    }


def _error(status: int, code: str, message: str) -> httpx.Response:
    body = {"object": "error", "status": status, "code": code, "message": message}
    return httpx.Response(status, json=body)


def _rate_limited_response(seconds: int) -> httpx.Response:
    return httpx.Response(
        429,
        headers={"Retry-After": str(seconds)},
        json={"object": "error", "status": 429, "code": "rate_limited", "message": "slow down"},
    )


class FakeNotion:
    """모의 Notion API와 가짜 시계. 응답마다 지연만큼 시계가 흐른다.

    `faults(호출 번호, method, route)`가 응답을 주면 그것을, 실수를 주면 그 호출의 응답 지연을 쓴다
    (지연이 요청 timeout을 넘으면 httpx.ReadTimeout).
    """

    def __init__(
        self, tree: Tree, *, latency: float = LATENCY, faults=None, database_as_page: int = 404
    ) -> None:
        self.tree = tree
        self.latency = latency
        # DB id로 GET /pages를 부를 때의 응답. 공식 문서에 없어 404(유력)와 400 둘 다 확인한다
        self.database_as_page = database_as_page
        self.faults = faults
        self.now = 1000.0
        self.calls: list[tuple[str, str]] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def _page(self, pid: str) -> dict:
        title = [{"plain_text": self.tree.titles[pid]}]
        return {
            "object": "page",
            "id": pid,
            "url": f"https://www.notion.so/{UUID(pid).hex}",
            "last_edited_time": EDITED,
            "properties": {"Name": {"id": "title", "type": "title", "title": title}},
        }

    def request(self, method: str, url: str, **kwargs) -> httpx.Response:
        assert kwargs["headers"]["Notion-Version"] == "2022-06-28"
        assert kwargs["headers"]["Authorization"] == f"Bearer {TOKEN}"
        route = url.removeprefix("https://api.notion.com/v1/")
        self.calls.append((method, route))
        injected = self.faults(len(self.calls), method, route) if self.faults else None
        latency = injected if isinstance(injected, float) else self.latency
        timeout = kwargs.get("timeout")
        if timeout is not None and latency > timeout:
            self.now += timeout
            raise httpx.ReadTimeout("모의 응답 시간 초과")
        self.now += latency
        if isinstance(injected, httpx.Response):
            return injected
        parts = route.split("/")
        tree = self.tree
        if method == "GET" and parts[0] == "pages":
            if parts[1] in tree.pages:
                return httpx.Response(200, json=self._page(parts[1]))
            if parts[1] in tree.databases and self.database_as_page == 400:
                return _error(400, "validation_error", "Provided ID is a database, not a page.")
            return _error(404, "object_not_found", "Could not find page.")
        if parts[0] == "databases":
            db = tree.databases.get(parts[1])
            if db is None or db["linked"]:
                return _error(404, "object_not_found", "Could not find database.")
            if method == "GET" and len(parts) == 2:
                return httpx.Response(
                    200,
                    json={
                        "object": "database",
                        "id": parts[1],
                        "title": [{"plain_text": db["title"]}],
                        "url": f"https://www.notion.so/{UUID(parts[1]).hex}",
                        "last_edited_time": EDITED,
                        "properties": {"Name": {"id": "title", "type": "title", "title": {}}},
                    },
                )
            assert method == "POST" and parts[2] == "query"
            body = kwargs.get("json") or {}
            listing = _listing(db["rows"], body.get("start_cursor"), body.get("page_size", 100))
            listing["results"] = [self._page(rid) for rid in listing["results"]]
            return httpx.Response(200, json=listing)
        assert method == "GET" and parts[0] == "blocks" and parts[2] == "children"
        if parts[1] not in tree.containers:
            return _error(404, "object_not_found", "Could not find block.")
        params = kwargs.get("params") or {}
        return httpx.Response(
            200,
            json=_listing(
                tree.containers[parts[1]], params.get("start_cursor"), params.get("page_size", 100)
            ),
        )


@dataclass
class Run:
    expected: set[str]
    emitted: list[str] = field(default_factory=list)  # 응답에 실린 순서 그대로(중복 포함)
    responses: list[dict] = field(default_factory=list)
    times: list[float] = field(default_factory=list)  # 응답마다 시작부터 흐른 모의 시간
    work_calls: list[int] = field(default_factory=list)  # 요청별 본문·DB 조회 호출 수(진전)
    stops: list[str] = field(default_factory=list)  # stop_reason 기록
    calls: int = 0
    elapsed: float = 0.0
    writes: int = 0
    error: tuple[int, str, str] | None = None
    looped: bool = False
    wall: float = 0.0

    @property
    def found(self) -> set[str]:
        """화면처럼 page_id로 합친 목록."""
        return set(self.emitted)

    @property
    def missing(self) -> int:
        return len(self.expected - self.found)

    @property
    def extra(self) -> int:
        return len(self.found - self.expected)

    @property
    def duplicates(self) -> int:
        return len(self.emitted) - len(self.found)

    @property
    def requests(self) -> int:
        return len(self.work_calls)

    @property
    def incomplete_flag(self) -> bool:
        """마지막 응답이 아직 남았다고 알렸는지(또는 실패했는지)."""
        if self.error or not self.responses:
            return True
        last = self.responses[-1]
        return bool(last.get("limit_reached") or last.get("next_cursor"))


def _is_work(route: str) -> bool:
    return route.startswith("blocks/") or route.endswith("/query")


def _body(root: str) -> dict:
    return {"notion_token": TOKEN, "page_url": f"https://www.notion.so/root-{UUID(root).hex}"}


def install(monkeypatch, tree: Tree, **fake_kwargs) -> FakeNotion:
    fake = FakeNotion(tree, **fake_kwargs)
    monkeypatch.setattr(
        httpx.Client, "request", lambda _client, method, url, **kw: fake.request(method, url, **kw)
    )
    clock = type("Clock", (), {"monotonic": staticmethod(fake.monotonic), "sleep": fake.sleep})
    monkeypatch.setattr(notion, "time", clock)
    monkeypatch.setattr(services, "time", clock)
    monkeypatch.setattr(notion, "_sleep", fake.sleep)
    monkeypatch.setattr(notion, "_next_allowed_at", 0.0)
    monkeypatch.setattr(notion, "MIN_REQUEST_INTERVAL_SECONDS", 0.38)
    return fake


def discover(fake: FakeNotion, root: str, *, max_requests: int = MAX_PREVIEW_REQUESTS) -> Run:
    """화면이 하듯 next_cursor를 따라간다. 한도로 멈추면 retry_after만큼 기다리고, 응답 지연으로
    멈추면 사용자가 [이어서 찾기]를 누른 셈으로 바로 이어 간다. 오류면 거기서 멈춘다."""
    run = Run(expected=fake.tree.expected(root))
    client = APIClient()
    body = _body(root)
    payload = dict(body)
    started, wall = fake.now, time.perf_counter()
    for _ in range(max_requests):
        before = len(fake.calls)
        with CaptureQueriesContext(connection) as queries:
            res = client.post(PREVIEW, payload, format="json")
        run.writes += sum(
            1 for q in queries.captured_queries if q["sql"].lstrip().upper().startswith(WRITE_VERBS)
        )
        run.work_calls.append(sum(1 for _, r in fake.calls[before:] if _is_work(r)))
        data = res.json()
        assert TOKEN not in json.dumps(data, ensure_ascii=False)
        if res.status_code != 200:
            run.error = (res.status_code, data["error_code"], data["message"])
            break
        run.times.append(fake.now - started)
        run.responses.append(data)
        run.emitted += [p["page_id"] for p in data["pages"]]
        if not data.get("next_cursor"):
            break
        if data.get("stop_reason"):
            run.stops.append(data["stop_reason"])
            fake.sleep(data.get("retry_after") or 0)
        payload = {**body, "cursor": data["next_cursor"]}
    else:
        run.looped = True
    run.calls = len(fake.calls)
    run.elapsed = fake.now - started
    run.wall = time.perf_counter() - wall
    return run


def _wait_job(job_id: str) -> Job:
    deadline = time.monotonic() + 30.0
    while time.monotonic() < deadline:
        job = Job.objects.get(pk=job_id)
        if job.status in (Job.Status.SUCCEEDED, Job.Status.FAILED):
            return job
        time.sleep(0.02)
    pytest.fail(f"Job {job_id}이 30초 안에 끝나지 않았습니다.")


def collect(root: str, page_ids: list[str]) -> Job:
    res = APIClient().post(COLLECT, {**_body(root), "selected_page_ids": page_ids}, format="json")
    assert res.status_code == 202, res.json()
    return _wait_job(res.json()["job_id"])


def once(match, injected):
    """`match(method, route)`에 처음 맞는 호출 하나에만 응답·지연을 주입한다."""
    fired = []

    def faults(_n, method, route):
        if not fired and match(method, route):
            fired.append(route)
            return injected
        return None

    return faults


def every(n_th: int, injected):
    def faults(n, _method, _route):
        return injected if n % n_th == 0 else None

    return faults


# --- 시나리오 (모두 결정적) ---


def descendants(n: int):
    """루트 아래 하위 페이지 n개를 가지 10개씩 깊이 1→2→3 순서로 채운 트리(최대 1,110개)."""

    def build() -> tuple[Tree, str]:
        t = Tree()
        sizes = [min(n, 10), min(max(n - 10, 0), 100)]
        sizes.append(n - sum(sizes))
        assert sizes[2] <= 1000
        below: list[str] = []
        for level in (2, 1, 0):
            count = sizes[level]
            groups = [below[i::count] for i in range(count)]
            below = [t.page(t.para(), *[t.child(c) for c in g]) for g in groups]
        return t, t.page(t.para(), *[t.child(c) for c in below], title=f"하위 {n}개")

    return build


def wide_deep() -> tuple[Tree, str]:
    """넓고 깊은 일반 페이지 트리. 루트 자식 171블록(2쪽), 토글·동기화 블록 안 페이지, 중복 참조,
    표(30행), 깊이 4 페이지(제외 대상)."""
    t = Tree()

    def lvl3() -> str:
        return t.page(t.para(), t.child(t.page(t.para("깊이 4"))))

    def lvl2() -> str:
        return t.page(t.para(), t.table(30), *[t.child(lvl3()) for _ in range(3)])

    def lvl1(i: int) -> str:
        kids = [lvl2() for _ in range(6)]
        if i % 5:
            return t.page(t.para(), *[t.child(k) for k in kids])
        nested = t.toggle(t.child(kids[0]), t.toggle(t.child(kids[1])))
        return t.page(t.para(), nested, *[t.child(k) for k in kids[2:]])

    tops = [lvl1(i) for i in range(40)]
    origin, origin_id = t.synced_origin(t.para("동기화 원본"), t.child(tops[1]))
    blocks = [t.para() for _ in range(128)]
    blocks += [origin, t.synced_ref(origin_id), t.synced_ref(origin_id)]
    blocks += [t.child(p) for p in tops] + [t.child(tops[0])]  # 같은 페이지 중복 참조
    return t, t.page(*blocks, title="넓고 깊은 루트")


def _row(t: Tree, i: int) -> str:
    if i % 10 == 0:  # 행 아래 하위 페이지(깊이 2)와 그 아래 페이지(깊이 3)
        return t.page(t.para(), t.child(t.page(t.para(), t.child(t.page(t.para())))))
    if i % 3 == 0:  # 본문이 빈 행
        return t.page()
    return t.page(t.para())


def inline_databases() -> tuple[Tree, str]:
    """페이지 안 DB 50행·160행(2쪽), 토글 안 DB, 링크된 DB 뷰(제외), 빈 본문 행."""
    t = Tree()
    db50 = t.database([_row(t, i) for i in range(50)], title="50행")
    db160 = t.database([_row(t, i) for i in range(160)], title="160행")
    linked = t.database([t.page(t.para()) for _ in range(5)], linked=True, title="링크된 뷰")
    root = t.page(
        t.para(), t.db_block(db50), t.toggle(t.db_block(db160)), t.db_block(linked), title="DB 허브"
    )
    return t, root


def wide_databases() -> tuple[Tree, str]:
    """하위 페이지 12개마다 페이지 안 DB(30행) + 루트에 DB 2개(40행)."""
    t = Tree()
    rooms = [
        t.page(t.para(), t.db_block(t.database([t.page(t.para()) for _ in range(30)])))
        for _ in range(12)
    ]
    dbs = [t.database([t.page(t.para()) for _ in range(40)]) for _ in range(2)]
    root = t.page(*[t.child(r) for r in rooms], *[t.db_block(d) for d in dbs], title="DB 여럿")
    return t, root


def fullpage_database() -> tuple[Tree, str]:
    """풀페이지 DB URL 1,000행(10쪽). 10행마다 하위 페이지 2단."""
    t = Tree()
    return t, t.database([_row(t, i) for i in range(1000)], title="풀페이지 DB")


def slow_parents() -> tuple[Tree, str]:
    """혼자서 시간 예산을 넘는 부모 2개: 중첩 토글 320개 페이지, 15,000행 DB가 있는 페이지."""
    t = Tree()
    heavy = t.page(*[t.toggle(t.toggle(t.child(t.page(t.para())))) for _ in range(160)])
    ledger = t.page(t.db_block(t.database([t.page() for _ in range(15000)], title="원장")))
    log = t.page(t.child(ledger))
    return t, t.page(t.child(heavy), t.child(log), t.para(), title="느린 부모")


SCENARIOS = {
    "descendants_10": descendants(10),
    "descendants_50": descendants(50),
    "descendants_160": descendants(160),
    "descendants_1000": descendants(1000),
    "wide_deep": wide_deep,
    "inline_databases": inline_databases,
    "wide_databases": wide_databases,
    "fullpage_database": fullpage_database,
    "slow_parents": slow_parents,
}


@pytest.fixture
def harness(monkeypatch, settings):
    settings.ROOT_URLCONF = __name__
    settings.DEV_BYPASS_AUTH = True

    def run(build, **kwargs) -> tuple[Run, FakeNotion]:
        tree, root = build()
        fake = install(monkeypatch, tree, **kwargs)
        return discover(fake, root), fake

    return run


def _assert_complete(run: Run) -> None:
    assert run.error is None and not run.looped
    assert (run.missing, run.extra, run.duplicates) == (0, 0, 0)
    assert run.writes == 0
    assert not run.incomplete_flag
    for data in run.responses:
        assert all(len(p["path"]) == p["depth"] + 1 <= 4 for p in data["pages"])
        assert REPORTED not in json.dumps(data, ensure_ascii=False)


# --- 하네스 자체 검증 ---


def test_ground_truth_matches_hand_counted_tree():
    t = Tree()
    beyond = t.page(t.para())
    d3 = t.page(t.child(beyond))
    d2 = t.page(t.child(d3))
    in_toggle = t.page(t.child(d2))
    sub = t.page(t.para())
    row_with_sub, empty_row = t.page(t.child(sub)), t.page()
    db = t.database([row_with_sub, empty_row])
    linked = t.database([t.page(t.para())], linked=True)
    root = t.page(t.toggle(t.child(in_toggle)), t.table(3), t.db_block(db), t.db_block(linked))

    expected = {UUID(p).hex for p in (root, in_toggle, d2, d3, row_with_sub, empty_row, sub)}
    assert t.expected(root) == expected
    assert UUID(beyond).hex not in t.expected(root)  # 깊이 4
    assert t.expected(db) == {UUID(p).hex for p in (db, row_with_sub, empty_row, sub)}
    for n in (10, 50, 160, 1000):
        tree, top = descendants(n)()
        assert len(tree.expected(top)) == n + 1


@pytest.mark.django_db
def test_harness_detects_missing_pages_and_never_really_sleeps(harness):
    # DB 조회를 모두 비우는 고장 난 Notion이면 하네스가 누락을 잡아야 한다.
    def empty_queries(_n, method, route):
        if method == "POST":
            return httpx.Response(200, json={"object": "list", "results": [], "has_more": False})
        return None

    broken, _ = harness(inline_databases, faults=empty_queries)
    assert broken.missing == 210 + 21 + 21  # 행 210개와 그 아래 2단
    assert broken.extra == broken.duplicates == 0

    big, _ = harness(fullpage_database)
    assert big.elapsed > 60  # 가짜 시계로는 몇 분이 흘렀지만
    assert big.wall < 60  # 실제로는 잠들지 않는다


# --- 미리보기: 완전성·진전·첫 응답 ---


@pytest.mark.django_db
@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_preview_discovers_everything_within_bounded_resumable_requests(harness, name):
    run, _ = harness(SCENARIOS[name])

    _assert_complete(run)
    assert run.stops == []
    # 이어 찾기마다 본문·DB 조회를 최소 1번은 끝낸다(끝없이 돌지 않는다)
    assert min(run.work_calls) >= 1
    # 첫 응답은 루트와 바로 아래까지만 싣고, 몇 초 안에 온다
    first = run.responses[0]["pages"]
    assert first[0]["depth"] == 0 and first[0]["parent_id"] is None
    assert all(p["depth"] <= 1 for p in first)
    assert run.times[0] < 10
    # 부모는 언제나 먼저 실린다
    order = {pid: i for i, pid in enumerate(run.emitted)}
    for data in run.responses:
        for p in data["pages"][1:] if data is run.responses[0] else data["pages"]:
            assert order[p["parent_id"]] < order[p["page_id"]]


@pytest.mark.django_db
def test_deadline_during_pagination_resumes_at_the_notion_cursor(harness):
    # 깊이 2 페이지의 15,000행 DB(150쪽)는 한 요청 예산 안에 다 읽을 수 없다
    run, _ = harness(slow_parents)
    _assert_complete(run)
    root = run.responses[0]["pages"][0]["page_id"]
    resumed = [
        item
        for data in run.responses
        if data["next_cursor"]
        for item in services._load_preview_frontier(data["next_cursor"], root)
        if item["kind"] == "database" and item["cursor"]
    ]
    # 다음 요청은 중간 쪽의 Notion cursor부터 읽어 같은 행을 다시 싣지 않는다
    assert resumed and run.duplicates == 0


def _depth1(tree: Tree, root: str) -> list[str]:
    return [b["id"] for b in tree.containers[root] if b["type"] == "child_page"]


# --- 미리보기: 한도·응답 지연·오류 구별 ---


@pytest.mark.django_db
def test_429_then_successful_retry_needs_no_error(harness):
    run, _ = harness(inline_databases, faults=every(25, _rate_limited_response(1)))
    plain, _ = harness(inline_databases)
    _assert_complete(run)
    # 대부분 요청 안에서 다시 시도해 이어지고, 예산 끝자락이면 짧게 멈췄다가 이어 간다
    assert set(run.stops) <= {"rate_limited"}
    assert all((d["retry_after"] or 0) <= 2 for d in run.responses)
    assert run.elapsed > plain.elapsed


@pytest.mark.django_db
def test_rate_limit_wait_beyond_budget_stops_with_retry_after_and_resumes(harness):
    # 이어 찾기 도중 Retry-After 45초: 요청 예산(20초) 안에 기다릴 수 없다
    tree, root = descendants(160)()
    hit = _depth1(tree, root)[3]
    target = lambda method, route: route == f"blocks/{hit}/children"  # noqa: E731
    run, _ = harness(lambda: (tree, root), faults=once(target, _rate_limited_response(45)))
    _assert_complete(run)
    assert run.stops == ["rate_limited"]
    stopped = next(d for d in run.responses if d["stop_reason"])
    assert stopped["retry_after"] >= 45 and stopped["next_cursor"] and stopped["pages"]


@pytest.mark.django_db
def test_rate_limiter_pushed_past_budget_returns_zero_progress_without_calling_notion(
    harness, monkeypatch
):
    tree, root = descendants(50)()
    fake = install(monkeypatch, tree)
    client, body = APIClient(), _body(root)
    first = client.post(PREVIEW, body, format="json").json()
    # 다른 요청이 받은 Retry-After로 공용 제한기가 30초 뒤까지 밀려 있다
    monkeypatch.setattr(notion, "_next_allowed_at", fake.now + 30)
    calls = len(fake.calls)
    paused = client.post(PREVIEW, {**body, "cursor": first["next_cursor"]}, format="json").json()
    assert paused["pages"] == [] and paused["stop_reason"] == "rate_limited"
    assert paused["retry_after"] == 30 and len(fake.calls) == calls
    fake.sleep(paused["retry_after"])
    resumed = client.post(PREVIEW, {**body, "cursor": paused["next_cursor"]}, format="json").json()
    assert resumed["stop_reason"] is None and resumed["pages"]


@pytest.mark.django_db
def test_http_timeout_moves_slow_container_back_and_other_branches_continue(harness, monkeypatch):
    tree, root = descendants(160)()
    slow_id = _depth1(tree, root)[3]
    slow = lambda method, route: route == f"blocks/{slow_id}/children"  # noqa: E731
    # 한 번 늦은 컨테이너는 큐 뒤로 보내고 다음 요청이 다른 가지를 먼저 찾는다
    run, _ = harness(lambda: (tree, root), faults=once(slow, 12.0))
    _assert_complete(run)
    assert run.stops == []

    # 늘 늦는 컨테이너 하나는 그 아래만 남긴다. 진전이 없는 요청은 이유를 알리고 멈춘다
    fake = install(monkeypatch, tree, faults=lambda _n, m, r: 12.0 if slow(m, r) else None)
    run = discover(fake, root, max_requests=15)
    below = tree.expected(slow_id) - {UUID(slow_id).hex}
    assert run.error is None and run.expected - run.found == below and run.duplicates == 0
    first_stop = next(i for i, d in enumerate(run.responses) if d["stop_reason"])
    assert {p["page_id"] for d in run.responses[: first_stop + 1] for p in d["pages"]} == run.found
    last = run.responses[-1]
    assert last["stop_reason"] == "timeout" and last["retry_after"] is None
    frontier = services._load_preview_frontier(last["next_cursor"], UUID(root).hex)
    assert [item["page_id"] for item in frontier] == [UUID(slow_id).hex]

    # 늘 늦는 컨테이너가 둘이어도 진전 없는 요청은 이유를 알리고 멈춘다(끝없이 이어 요청하지 않는다)
    pair = {f"blocks/{pid}/children" for pid in _depth1(tree, root)[3:5]}
    fake = install(monkeypatch, tree, faults=lambda _n, _m, r: 12.0 if r in pair else None)
    run = discover(fake, root, max_requests=15)
    assert [d["stop_reason"] for d in run.responses[-3:]] == ["timeout"] * 3


@pytest.mark.django_db
def test_descendant_lost_during_discovery_is_skipped_and_discovery_finishes(harness):
    # 찾는 사이 하위 페이지가 지워지거나 연결이 끊기면(404·403) 그 아래만 빼고 끝까지 찾는다
    tree, root = descendants(160)()
    gone = _depth1(tree, root)[3]
    below = tree.expected(gone) - {UUID(gone).hex}
    # API가 읽어 주지 않는 블록(400, AI 블록 등)도 같다
    for status, code in (
        (404, "object_not_found"),
        (403, "restricted_resource"),
        (400, "validation_error"),
    ):

        def lost(_n, _method, route, status=status, code=code):
            return _error(status, code, "gone") if route == f"blocks/{gone}/children" else None

        run, _ = harness(lambda: (tree, root), faults=lost)
        assert run.error is None and not run.looped and not run.incomplete_flag
        assert run.expected - run.found == below and run.extra == run.duplicates == 0
    # 루트 자체를 읽지 못하면 그대로 오류다
    on_root = lambda method, route: route == f"blocks/{root}/children"  # noqa: E731
    missing = _error(404, "object_not_found", "x")
    run, _ = harness(lambda: (tree, root), faults=once(on_root, missing))
    assert run.error[:2] == (400, "NOTION_AUTH_ERROR")


@pytest.mark.django_db
def test_rejected_child_databases_are_reported_by_id(harness):
    # 거절된 DB는 목록에 없으므로 따로 알린다. 읽지 못한 하위 페이지는 넣지 않는다
    tree, root = descendants(160)()
    parents = _depth1(tree, root)
    rejected = [tree.database([], linked=True) for _ in range(3)]
    for page, db in zip((root, parents[0], parents[-1]), rejected, strict=True):
        tree.containers[page].append(tree.db_block(db))
    # 여러 페이지에 놓인 동기화 블록의 DB는 이어 찾는 응답마다 다시 온다. 화면은 id로 합친다
    shared = tree.database([], linked=True)
    origin, origin_id = tree.synced_origin(tree.db_block(shared))
    tree.containers[root].append(origin)
    for page in parents:
        tree.containers[page].append(tree.synced_ref(origin_id))
    gone = f"blocks/{parents[3]}/children"

    run, _ = harness(
        lambda: (tree, root),
        faults=lambda _n, _m, r: _error(404, "object_not_found", "gone") if r == gone else None,
    )

    assert run.error is None and not run.incomplete_flag and run.requests > 1
    ids = [i for data in run.responses for i in data["skipped_database_ids"]]
    assert set(ids) == {*rejected, shared} and len(ids) > 4


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    "status,error_code",
    [(400, "INVALID_SOURCE_INPUT"), (403, "NOTION_AUTH_ERROR"), (404, "NOTION_AUTH_ERROR")],
)
def test_only_a_child_database_rejected_on_its_first_page_is_skipped(harness, status, error_code):
    tree = Tree()
    db = tree.database([tree.page() for _ in range(160)])  # 2쪽
    page = tree.page(tree.para("본문"), tree.db_block(db))

    def reject_query(nth: int):
        queries = []

        def faults(_n, _method, route):
            if route.endswith("/query"):
                queries.append(route)
                if len(queries) == nth:
                    return _error(status, "rejected", "no")
            return None

        return faults

    run, _ = harness(lambda: (tree, page), faults=reject_query(1))
    assert run.error is None and not run.incomplete_flag and run.found == {UUID(page).hex}
    run, _ = harness(lambda: (tree, page), faults=reject_query(2))
    assert run.error[:2] == (400, error_code)
    # 수집도 행이 빠진 본문을 새 버전으로 저장하지 않는다
    harness(lambda: (tree, page))[1].faults = reject_query(2)
    collect(page, [UUID(page).hex])
    assert SourceDocument.objects.count() == 0

    # 루트가 DB면 첫 쪽 거절도 오류다. 루트만 담은 정상 응답으로 바꾸지 않는다
    run, fake = harness(lambda: (tree, db), faults=reject_query(1))
    assert run.error[:2] == (400, error_code)
    fake.faults = reject_query(1)
    res = APIClient().post(COLLECT, _body(db), format="json")
    job = _wait_job(res.json()["job_id"])
    assert job.status == Job.Status.FAILED and job.error_message.startswith(error_code)


@pytest.mark.django_db
def test_root_failures_and_unrelated_upstream_errors_stay_errors(harness, monkeypatch):
    tree, root = descendants(10)()
    build = lambda: (tree, root)  # noqa: E731
    on_root = lambda method, route: route.startswith("pages/")  # noqa: E731
    # 토큰 오류·권한 없음·응답 지연은 루트에서 나면 그대로 오류다
    run, _ = harness(build, faults=once(on_root, _error(401, "unauthorized", "bad")))
    assert run.error[:2] == (400, "NOTION_AUTH_ERROR") and not run.responses
    run, fake = harness(build, faults=once(on_root, _error(403, "restricted_resource", "no")))
    assert run.error[:2] == (400, "NOTION_AUTH_ERROR")
    assert [m for m, _ in fake.calls] == ["GET"]  # 403은 DB로 다시 묻지 않는다
    run, _ = harness(build, faults=once(on_root, 12.0))
    assert run.error[:2] == (502, "NOTION_UPSTREAM_ERROR") and "응답 시간" in run.error[2]
    # 루트 확인 뒤 5xx는 부분 성공으로 바꾸지 않는다(앞선 응답의 페이지는 화면에 남는다)
    child = lambda method, route: route.startswith("blocks/") and root not in route  # noqa: E731
    run, _ = harness(build, faults=once(child, _error(500, "internal_server_error", "x")))
    assert run.error[:2] == (502, "NOTION_UPSTREAM_ERROR")
    assert REPORTED not in run.error[2]
    assert len(run.found) == 11  # 첫 응답(루트+깊이 1)은 이미 받았다

    # 이어 찾는 사이 토큰이 무효가 되면 인증 오류다
    fake = install(monkeypatch, tree)
    client, body = APIClient(), _body(root)
    first = client.post(PREVIEW, body, format="json").json()
    fake.faults = lambda *_: _error(401, "unauthorized", "bad")
    res = client.post(PREVIEW, {**body, "cursor": first["next_cursor"]}, format="json")
    assert res.status_code == 400 and res.json()["error_code"] == "NOTION_AUTH_ERROR"


@pytest.mark.django_db
def test_continuation_cannot_be_forged_or_reused_for_another_root(harness, monkeypatch):
    tree, root = descendants(50)()
    install(monkeypatch, tree)
    client, body = APIClient(), _body(root)
    first = client.post(PREVIEW, body, format="json").json()
    frontier = services._load_preview_frontier(first["next_cursor"], UUID(root).hex)
    assert frontier and all(item["depth"] < services.MAX_NOTION_PAGE_DEPTH for item in frontier)
    other = {**body, "page_url": f"https://www.notion.so/{UUID(int=999_999).hex}"}
    tampered = first["next_cursor"][:-2] + ("AA" if first["next_cursor"][-2:] != "AA" else "BB")
    for payload in ({**body, "cursor": tampered}, {**other, "cursor": first["next_cursor"]}):
        res = client.post(PREVIEW, payload, format="json")
        assert res.status_code == 400 and res.json()["error_code"] == "INVALID_SOURCE_INPUT"
    # 미리보기 전용 cursor는 수집 요청에 섞이지 않는다(검증 단계에서 버려진다)
    from collector.serializers import NotionCollectRequestSerializer

    data = {**body, "cursor": first["next_cursor"], "selected_page_ids": [UUID(root).hex]}
    serializer = NotionCollectRequestSerializer(data=data)
    assert serializer.is_valid() and "cursor" not in serializer.validated_data


# --- 풀페이지 DB ---


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("database_as_page", [400, 404])
def test_fullpage_database_preview_and_collection_keep_table_and_row_bodies(
    harness, monkeypatch, database_as_page
):
    t = Tree()
    with_body, empty = t.page(t.para("행 본문입니다")), t.page()
    db = t.database([with_body, empty], title="학습 DB")
    run, _ = harness(lambda: (t, db), database_as_page=database_as_page)
    _assert_complete(run)
    first = run.responses[0]["pages"]
    assert first[0]["title"] == "학습 DB" and len(first) == 3

    job = collect(db, [UUID(db).hex, UUID(with_body).hex, UUID(empty).hex])
    assert job.status == Job.Status.SUCCEEDED, job.error_message
    summary = job.result_summary
    assert summary["documents_collected"] == 2 and summary["failed_page_ids"] == []
    assert summary["skipped_page_ids"] == [UUID(empty).hex]
    table = " ".join(
        SourceChunk.objects.filter(source_version__document__external_id=UUID(db).hex).values_list(
            "body_text", flat=True
        )
    )
    # DB 원문은 속성 표(행 제목)를, 본문 있는 행은 자기 원문을 가진다
    assert t.titles[with_body] in table and t.titles[empty] in table
    row = SourceChunk.objects.get(source_version__document__external_id=UUID(with_body).hex)
    assert "행 본문입니다" in row.body_text


# --- 제목 없는 하위 페이지 ---


@pytest.mark.django_db(transaction=True)
def test_untitled_child_page_preview_path_passes_recommendation_and_matches_stored_title(
    harness, monkeypatch
):
    from wiki.schema.views import RecommendationRequest

    t = Tree()
    empty, blank = t.page(t.para("본문 A")), t.page(t.para("본문 B"), title="   ")
    t.titles[empty] = ""
    root = t.page(t.child(empty), t.child(blank), title="루트")
    run, _ = harness(lambda: (t, root))
    pages = {p["page_id"]: p for p in run.responses[0]["pages"]}
    untitled = [pages[UUID(pid).hex] for pid in (empty, blank)]
    data = {
        "collection_job_id": str(UUID(int=1)),
        "documents": [
            {"source_document_id": str(UUID(int=2)), "path": p["path"]} for p in untitled
        ],
    }
    request = RecommendationRequest(data=data)
    assert request.is_valid(), request.errors

    job = collect(root, [UUID(empty).hex, UUID(blank).hex])
    assert job.status == Job.Status.SUCCEEDED, job.error_message
    for p in untitled:
        stored = SourceDocument.objects.get(source_type="notion", external_id=p["page_id"])
        assert p["title"] == p["path"][-1] == stored.title


# --- 부분 미리보기 → 곧바로 선택 수집 ---


@pytest.mark.django_db(transaction=True)
def test_partial_preview_then_immediate_selected_collection(harness, monkeypatch):
    tree, root = descendants(1000)()
    fake = install(monkeypatch, tree)
    first = APIClient().post(PREVIEW, _body(root), format="json").json()
    assert first["next_cursor"] and len(first["pages"]) == 11
    job = collect(root, [p["page_id"] for p in first["pages"]])
    assert job.status == Job.Status.SUCCEEDED, job.error_message
    assert job.result_summary["documents_collected"] == 11
    assert job.result_summary["failed_page_ids"] == []
    assert fake.calls  # 모의 Notion만 불렀다


@pytest.mark.django_db(transaction=True)
def test_collect_start_while_limiter_is_pushed_reports_rate_limit_then_succeeds(monkeypatch):
    tree, root = descendants(10)()
    fake = install(monkeypatch, tree)
    monkeypatch.setattr(notion, "_next_allowed_at", fake.now + 30)
    body = {**_body(root), "selected_page_ids": [UUID(root).hex]}
    res = APIClient().post(COLLECT, body, format="json")
    # 시작 전 루트 확인(5초)이 한도 대기를 넘으면 원래 문구가 아니라 한도 문구로 알린다
    assert res.status_code == 502 and "요청 한도" in res.json()["message"]
    assert REPORTED not in res.json()["message"]
    fake.sleep(30)
    assert collect(root, [UUID(root).hex]).status == Job.Status.SUCCEEDED


# --- 수집 Job: 느린 하위 페이지가 저장한 페이지를 무효화하지 않는다 ---


def _collect_tree():
    t = Tree()
    a, b, c = (t.page(t.para(f"본문 {i}")) for i in range(3))
    huge = t.page(t.para(), t.db_block(t.database([t.page() for _ in range(25_000)])))
    return t, t.page(t.child(a), t.child(b), t.child(c), t.child(huge)), (a, b, c, huge)


@pytest.mark.django_db(transaction=True)
def test_collection_waits_out_a_long_retry_after(monkeypatch):
    tree, root, (a, b, c, _huge) = _collect_tree()
    # b의 확인 요청이 Retry-After 60초를 받아도 하위 페이지 확인 예산(90초) 안에서 기다린다
    fake = install(
        monkeypatch,
        tree,
        faults=once(lambda m, r: r == f"pages/{b}", _rate_limited_response(60)),
    )
    job = collect(root, [UUID(p).hex for p in (a, b, c)])
    assert job.status == Job.Status.SUCCEEDED, job.error_message
    assert job.result_summary["documents_collected"] == 3
    assert job.result_summary["failed_page_ids"] == []
    assert fake.calls.count(("GET", f"pages/{b}")) == 2


@pytest.mark.django_db(transaction=True)
def test_collection_isolates_a_page_that_exceeds_its_time_budget(monkeypatch):
    tree, root, (a, b, c, huge) = _collect_tree()
    install(monkeypatch, tree)
    # huge는 25,000행 DB(250쪽) 때문에 본문 읽기 예산(90초)을 넘는다
    job = collect(root, [UUID(p).hex for p in (a, huge, b, c)])
    assert job.status == Job.Status.SUCCEEDED, job.error_message
    assert job.result_summary["documents_collected"] == 3
    assert job.result_summary["failed_page_ids"] == [UUID(huge).hex]
    assert SourceDocument.objects.count() == 3

    # 고른 페이지가 모두 실패하면 부분 성공이 아니라 실패다
    alone = collect(root, [UUID(huge).hex])
    assert alone.status == Job.Status.FAILED and "제한 시간" in alone.error_message


@pytest.mark.django_db(transaction=True)
def test_collection_isolates_a_page_the_api_refuses_to_read(monkeypatch):
    tree, root, (a, b, c, _huge) = _collect_tree()
    refused = _error(400, "validation_error", "Block type ai_block is not supported via the API.")
    install(monkeypatch, tree, faults=once(lambda m, r: r == f"blocks/{b}/children", refused))
    job = collect(root, [UUID(p).hex for p in (a, b, c)])
    assert job.status == Job.Status.SUCCEEDED, job.error_message
    assert job.result_summary["failed_page_ids"] == [UUID(b).hex]


@pytest.mark.django_db(transaction=True)
def test_collection_auth_failure_still_fails_the_whole_job(monkeypatch):
    tree, root, (a, b, c, _huge) = _collect_tree()
    fake = install(monkeypatch, tree)
    calls = []

    def revoked(n, method, route):
        calls.append(route)
        return _error(401, "unauthorized", "bad") if len(calls) > 1 else None

    fake.faults = revoked
    job = collect(root, [UUID(p).hex for p in (a, b, c)])
    assert job.status == Job.Status.FAILED and "NOTION_AUTH_ERROR" in job.error_message


# --- 매일 재조회: 이미 수집한 원문만, 읽지 못한 문서는 지난 버전 그대로 ---


@pytest.fixture
def refresh(transactional_db, monkeypatch, settings):
    """페이지·DB를 하나씩 수집해 두고 (가짜 Notion, 다음 날 재조회 함수)를 돌려준다."""
    settings.ROOT_URLCONF = __name__
    settings.DEV_BYPASS_AUTH = True
    settings.NOTION_API_TOKEN = TOKEN

    def start(tree: Tree, *pages: str):
        fake = install(monkeypatch, tree)
        for page in pages:
            assert collect(page, [UUID(page).hex]).status == Job.Status.SUCCEEDED

        def run() -> int:
            fake.calls.clear()
            return services.refresh_tracked_sources()["notion_updated"]

        return fake, run

    return start


def _bodies(page: str) -> list[str]:
    versions = SourceVersion.objects.filter(document__external_id=UUID(page).hex)
    return list(versions.order_by("version_no").values_list("body_md", flat=True))


def test_refresh_reads_only_collected_sources_and_skips_unchanged_pages(refresh, monkeypatch):
    t = Tree()
    row = t.page()
    plain, db, hidden = t.page(t.para("본문")), t.database([row]), t.page(t.para("숨김"))
    fake, run = refresh(t, plain, db, hidden)
    SourceDocument.objects.filter(external_id=UUID(hidden).hex).update(archived_at=timezone.now())

    assert run() == 0
    assert [r for _, r in fake.calls if r.startswith("blocks/")] == []  # 수정 시각이 그대로다
    assert not [r for _, r in fake.calls if hidden in r]

    # DB에 행이 늘면 속성 표만 새 버전이 된다. 새 행과 새 하위 페이지는 원문으로 만들지 않는다
    t.databases[db]["rows"].append(t.page(t.para("새 행"), title="추가된 행"))
    monkeypatch.setitem(globals(), "EDITED", "2026-12-02T00:00:00.000Z")
    t.containers[plain] += [t.para("덧붙인 문단"), t.child(t.page(t.para("새 하위")))]
    assert run() == 2
    assert "추가된 행" in _bodies(db)[1] and "덧붙인 문단" in _bodies(plain)[1]
    assert SourceDocument.objects.count() == 3 and len(_bodies(hidden)) == 1


def test_refresh_skips_unreadable_pages_and_stops_only_when_every_page_would_fail(refresh):
    t = Tree()
    pages = [t.page(t.para(f"본문 {i}"), t.db_block(t.database([t.page()]))) for i in range(5)]
    fake, run = refresh(t, *pages)
    refused = {
        f"pages/{pages[0]}": _error(404, "object_not_found", "no"),
        f"databases/{pages[0]}": _error(404, "object_not_found", "no"),
        f"blocks/{pages[1]}/children": _error(400, "validation_error", "ai_block"),
        f"pages/{pages[2]}": _error(403, "restricted_resource", "no"),
        f"blocks/{pages[3]}/children": _error(502, "bad_gateway", "no"),
    }
    fake.faults = lambda _n, _method, route: refused.get(route)
    t.containers[pages[4]].append(t.para("바뀐 문단"))
    assert run() == 1 and "바뀐 문단" in _bodies(pages[4])[1]

    fake.faults = lambda *_: _error(401, "unauthorized", "bad")
    assert run() == 0 and len(fake.calls) == 1
    fake.faults = lambda *_: _rate_limited_response(60)
    assert run() == 0 and len(fake.calls) == 2  # 첫 문서가 한도로 포기하면 남은 문서도 그만둔다


def test_refresh_does_not_save_a_body_cut_at_the_block_limit(refresh):
    t = Tree()
    # 하위 페이지가 있으면 수정 시각과 무관하게 매번 본문을 읽는다
    paragraphs = [t.para(f"문단 {i}") for i in range(notion.MAX_TOTAL_BLOCKS - 5)]
    page = t.page(t.child(t.page()), *paragraphs)
    _, run = refresh(t, page)
    t.containers[page].insert(0, t.para("맨 위 문단"))
    assert run() == 1 and "맨 위 문단" in _bodies(page)[1]

    t.containers[page][:0] = [t.para(f"더한 문단 {i}") for i in range(10)]
    assert run() == 0 and len(_bodies(page)) == 2


@pytest.mark.parametrize("status", [400, 403, 404])
def test_refresh_keeps_the_version_when_a_database_it_used_to_read_is_rejected(refresh, status):
    t = Tree()
    db, emptied = (t.database([t.page(title="표 행")]) for _ in range(2))
    linked = t.database([], linked=True)  # 처음부터 읽지 못한 DB는 계속 그 DB만 건너뛴다
    page = t.page(t.para("본문"), t.db_block(db))
    other = t.page(t.para("본문"), t.db_block(emptied), t.db_block(linked))
    fake, run = refresh(t, page, other)
    reject = f"databases/{db}/query"
    fake.faults = lambda _n, _m, route: (
        _error(status, "rejected", "no") if route == reject else None
    )
    t.containers[page].append(t.para("바뀐 문단"))
    t.databases[emptied]["rows"] = []

    assert run() == 1
    assert len(_bodies(page)) == 1
    assert "표 행" not in _bodies(other)[1]  # 정말로 비운 DB는 비운 대로 저장한다

    # 사용자가 직접 다시 수집하면 전처럼 거절된 DB만 빼고 저장한다
    collect(page, [UUID(page).hex])
    assert "바뀐 문단" in _bodies(page)[1] and "표 행" not in _bodies(page)[1]
