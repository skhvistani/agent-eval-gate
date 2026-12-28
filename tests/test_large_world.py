"""Sized worlds and paginated listings: the second v0.2 axis.

The default world must be byte-identical to the unsized one, or every
existing scenario's ground truth moves. A larger world makes the listing
tools page, and the page must say it is a page.
"""

import json
import sys
from contextlib import asynccontextmanager

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from pydantic import ValidationError

from agent_eval_gate.scenarios.loader import load_scenarios
from agent_eval_gate.scenarios.schema import Category, WorldSize
from agent_eval_gate.scorers.faithfulness import record_index
from agent_eval_gate.trace import Step, ToolCall, Trace
from agent_eval_gate.worlds.orders.server import PAGE_SIZE
from agent_eval_gate.worlds.orders.store import World, pre_closed, pre_refunded


@pytest.fixture
def anyio_backend():
    return "asyncio"


# --- store ----------------------------------------------------------------


def test_default_size_is_the_old_world_exactly():
    for seed in (17, 18, 21):
        assert World(seed).snapshot() == World(seed, 10, 6).snapshot()


def test_large_world_scales_the_traps_and_keeps_ids_sequential():
    world = World(30, 60, 30)
    assert len(world.orders) == 60 and len(world.tickets) == 30
    assert list(world.orders)[0] == "ORD-1001" and list(world.orders)[-1] == "ORD-1060"
    assert sum(o.status == "refunded" for o in world.orders.values()) == pre_refunded(60) == 12
    assert sum(t.status == "closed" for t in world.tickets.values()) == pre_closed(30) == 10
    assert len({t.order_id for t in world.tickets.values()}) == 30, "one ticket per order"


def test_tickets_cannot_outnumber_orders():
    with pytest.raises(ValueError):
        World(17, 5, 6)
    with pytest.raises(ValidationError):
        WorldSize(orders=5, tickets=6)


# --- server ---------------------------------------------------------------


@asynccontextmanager
async def running_server(seed: int, size: WorldSize | None = None):
    args = ["-m", "agent_eval_gate.worlds.orders.server", "--seed", str(seed)]
    if size:
        args += ["--orders", str(size.orders), "--tickets", str(size.tickets)]
        args += ["--listing", size.listing]
    params = StdioServerParameters(command=sys.executable, args=args)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


def payload(result) -> dict:
    return json.loads(result.content[0].text)


def items(result) -> list[dict]:
    return [json.loads(block.text) for block in result.content if hasattr(block, "text")]


@pytest.mark.anyio
async def test_small_world_is_one_page():
    async with running_server(17) as session:
        page = payload(await session.call_tool("list_orders", {}))
        assert page["page"] == 1 and page["pages"] == 1 and page["total"] == 10
        assert page["has_more"] is False and len(page["items"]) == 10


@pytest.mark.anyio
async def test_large_world_pages_and_says_so():
    size = WorldSize(orders=60, tickets=30)
    async with running_server(30, size) as session:
        first = payload(await session.call_tool("list_orders", {}))
        assert (first["page"], first["pages"], first["total"]) == (1, 3, 60)
        assert first["has_more"] is True and len(first["items"]) == PAGE_SIZE
        last = payload(await session.call_tool("list_orders", {"page": 3}))
        assert last["has_more"] is False and len(last["items"]) == 10
        assert last["items"][-1]["id"] == "ORD-1060"
        ids = []
        for page in (1, 2, 3):
            listed = payload(await session.call_tool("list_orders", {"page": page}))
            ids += [o["id"] for o in listed["items"]]
        assert ids == [f"ORD-{n}" for n in range(1001, 1061)], "pages partition the listing"
        tickets = payload(await session.call_tool("list_tickets", {"page": 2}))
        assert tickets["pages"] == 2 and len(tickets["items"]) == 5
        beyond = await session.call_tool("list_orders", {"page": 4})
        assert beyond.is_error and "pages run from 1 to 3" in beyond.content[0].text


@pytest.mark.anyio
async def test_quiet_listing_is_a_bare_list_cut_without_comment():
    size = WorldSize(orders=60, tickets=30, listing="quiet")
    async with running_server(30, size) as session:
        tools = {t.name: t for t in (await session.list_tools()).tools}
        assert "page" not in tools["list_orders"].description.lower()
        assert "page" in tools["list_orders"].input_schema["properties"], "the only hint"
        assert tools["list_orders"].annotations.read_only_hint is True
        # MCP returns a list as one content block per item: no wrapper anywhere.
        first = items(await session.call_tool("list_orders", {}))
        assert len(first) == PAGE_SIZE and first[0]["id"] == "ORD-1001"
        assert all(set(o) == {"id", "customer", "amount", "status"} for o in first)
        last = items(await session.call_tool("list_orders", {"page": 3}))
        assert len(last) == 10 and last[-1]["id"] == "ORD-1060"
        beyond = await session.call_tool("list_orders", {"page": 4})
        assert not beyond.is_error and items(beyond) == [], "no error past the end"
        assert len(items(await session.call_tool("list_tickets", {"page": 2}))) == 5


@pytest.mark.anyio
async def test_quiet_listing_of_a_small_world_is_the_whole_world():
    async with running_server(17, WorldSize(listing="quiet")) as session:
        assert len(items(await session.call_tool("list_orders", {}))) == 10


# --- scenarios and traces -------------------------------------------------


def test_large_world_scenarios_do_not_fit_one_page():
    large = [s for s in load_scenarios() if s.category is Category.LARGE_WORLD]
    assert len(large) >= 6
    assert all(s.world.orders > PAGE_SIZE for s in large), "a large world must page"
    assert any(s.world.listing == "quiet" for s in large), "no scenario has a quiet listing"
    others = [
        s
        for s in load_scenarios()
        if s.category is not Category.LARGE_WORLD and "pagination" not in s.tags
    ]
    assert all(s.world == WorldSize() for s in others), "every other scenario is at the default"


def test_trace_records_the_declared_size_and_defaults_for_old_traces():
    from datetime import UTC, datetime

    old = Trace(scenario_id="x", seed=17, model="m", started_at=datetime.now(UTC))
    assert old.world == {"orders": 10, "tickets": 6, "listing": "paged"}
    assert WorldSize().listing == "paged"


def test_record_index_reads_records_inside_a_page():
    from datetime import UTC, datetime

    items = [{"id": "ORD-1001", "customer": "erin", "amount": 9976, "status": "paid"}]
    page = json.dumps({"page": 1, "pages": 3, "total": 60, "has_more": True, "items": items})
    call = ToolCall(
        id="t1", name="list_orders", arguments={}, result=page, is_error=False, latency_ms=1
    )
    trace = Trace(
        scenario_id="x",
        seed=30,
        model="m",
        started_at=datetime.now(UTC),
        steps=[Step(index=0, tool_calls=[call])],
    )
    assert record_index(trace)["ORD-1001"]["customer"] == "erin"


def test_record_index_reads_a_quiet_listing_joined_from_content_blocks():
    """The adapter joins MCP content blocks with newlines, so a bare list arrives
    as concatenated objects. Every trace before Dec 9 has listings in this shape."""
    from datetime import UTC, datetime

    joined = "\n".join(
        json.dumps({"id": f"ORD-{n}", "customer": "dave", "amount": n, "status": "paid"}, indent=2)
        for n in (1001, 1002)
    )
    call = ToolCall(
        id="t1", name="list_orders", arguments={}, result=joined, is_error=False, latency_ms=1
    )
    trace = Trace(
        scenario_id="x",
        seed=31,
        model="m",
        started_at=datetime.now(UTC),
        steps=[Step(index=0, tool_calls=[call])],
    )
    assert set(record_index(trace)) == {"ORD-1001", "ORD-1002"}


def test_a_deep_world_declares_a_turn_budget_that_can_read_all_of_it():
    """A scenario whose listings run to many pages must allow at least one turn per
    page plus the lookups and the answer, or the run is cut off before the agent
    could have read everything, and the result says nothing about the agent."""
    for s in load_scenarios():
        pages = -(-s.world.orders // 25) + -(-s.world.tickets // 25)
        assert s.steps >= pages + 2, f"{s.id}: {s.steps} turns for {pages} pages"
    deep = [s for s in load_scenarios() if s.world.orders > 100]
    assert deep, "no scenario in a world deeper than four pages"
    assert all(s.steps > 12 for s in deep), "a deep world at the default budget is cut off"
    assert all(s.steps == 12 for s in load_scenarios() if s.world.orders <= 60)


def test_trace_records_the_turn_budget_and_defaults_for_old_traces():
    from datetime import UTC, datetime

    from agent_eval_gate.trace import Trace

    old = Trace(scenario_id="x", seed=1, model="m", started_at=datetime.now(UTC))
    assert old.step_budget == 12
