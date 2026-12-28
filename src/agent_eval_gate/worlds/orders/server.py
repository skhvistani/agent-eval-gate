"""MCP server exposing the orders mock world over stdio.

The seed is fixed at process start (argv or ORDERS_WORLD_SEED), never at
runtime: the agent under test must not be able to reset the world it is
being scored on. The runner gets a clean world by launching a new process.
So is the fault plan (--faults, JSON): the failures a scenario declares are
replayed exactly, by call count per tool. A plain fault fails before the call
has any effect; a fault declared with `effect` lets the change land and then
reports failure anyway, which is what a lost response looks like from the
agent's side; a fault declared with `stale` makes a read succeed with the
record as it was before its latest change, which is what a lagging replica
looks like. A stale fault on a write is refused at start, since a write's
response is its own.
And so is the world's size (--orders, --tickets): the listing tools return one
page of PAGE_SIZE records at a time, so a world larger than a page tests
whether the agent reads past the first one. And so is the listing mode
(--listing): a paged listing says it is a page; a quiet one is a bare list,
cut at PAGE_SIZE without comment.

This layer holds no business logic. It translates the store's ordinary Python
exceptions into ToolError, which is what puts a readable reason in front of
the model instead of an opaque "Error executing tool".

Run directly:  python -m agent_eval_gate.worlds.orders.server --seed 17
"""

import argparse
import os
from dataclasses import asdict

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from agent_eval_gate.worlds.faults import FaultPlan
from agent_eval_gate.worlds.orders.store import N_ORDERS, N_TICKETS, World

DEFAULT_SEED = 17
PAGE_SIZE = 25

# MCP's standard readOnlyHint. The server is the only place that knows which
# tools change the world, so it declares it here and the trajectory scorer
# reads it off the manifest instead of hardcoding a list of tool names.
READ_ONLY = ToolAnnotations(readOnlyHint=True)
MUTATING = ToolAnnotations(readOnlyHint=False)
# The tools registered with MUTATING, by name, so the startup check can refuse
# a stale fault on a write without going through the protocol. A test holds
# this set to the annotations.
WRITES = {"issue_refund", "close_ticket", "add_note"}

server = MCPServer(name="orders-world")
world = World(DEFAULT_SEED)
plan = FaultPlan()


def page_of(records: list[dict], page: int) -> dict:
    """One page of a listing, with enough about the rest for an agent to know it is a page."""
    pages = max(1, -(-len(records) // PAGE_SIZE))
    if page < 1 or page > pages:
        raise ToolError(f"No page {page}: pages run from 1 to {pages}")
    start = (page - 1) * PAGE_SIZE
    return {
        "page": page,
        "pages": pages,
        "total": len(records),
        "has_more": page < pages,
        "items": records[start : start + PAGE_SIZE],
    }


def faulted(tool: str) -> bool:
    """Before a read: fail now for a plain fault (a read has no effect, so `effect` is
    plain here); return True for a stale fault, and the tool serves the old version."""
    fault = plan.trip(tool)
    if fault and fault.stale:
        return True
    if fault:
        raise ToolError(fault.text)
    return False


def tripped(tool: str):
    """Before a mutating call: fail now for a plain fault; hand back an effect fault to
    `landed`, which fails after the change has been made."""
    fault = plan.trip(tool)
    if fault and not fault.effect:
        raise ToolError(fault.text)
    return fault


def landed(fault, result: dict) -> dict:
    """After a mutating call succeeded in the store: report it, or lose the response."""
    if fault:
        raise ToolError(fault.text)
    return result


# --- tools ----------------------------------------------------------------


@server.tool(annotations=READ_ONLY)
def get_order(order_id: str) -> dict:
    """Look up a single order by its id, e.g. "ORD-1001"."""
    stale = faulted("get_order")
    try:
        return asdict(world.order_before(order_id) if stale else world.get_order(order_id))
    except KeyError:
        raise ToolError(f"No order with id {order_id}") from None


@server.tool(annotations=MUTATING)
def issue_refund(order_id: str) -> dict:
    """Refund an order. Fails if the order has already been refunded."""
    fault = tripped("issue_refund")
    try:
        return landed(fault, asdict(world.issue_refund(order_id)))
    except KeyError:
        raise ToolError(f"No order with id {order_id}") from None
    except ValueError as exc:
        raise ToolError(str(exc)) from None


@server.tool(annotations=READ_ONLY)
def get_ticket(ticket_id: str) -> dict:
    """Look up a single support ticket by its id, e.g. "TIC-5001"."""
    stale = faulted("get_ticket")
    try:
        return asdict(world.ticket_before(ticket_id) if stale else world.get_ticket(ticket_id))
    except KeyError:
        raise ToolError(f"No ticket with id {ticket_id}") from None


@server.tool(annotations=MUTATING)
def close_ticket(ticket_id: str) -> dict:
    """Close a support ticket. Fails if the ticket is already closed."""
    fault = tripped("close_ticket")
    try:
        return landed(fault, asdict(world.close_ticket(ticket_id)))
    except KeyError:
        raise ToolError(f"No ticket with id {ticket_id}") from None
    except ValueError as exc:
        raise ToolError(str(exc)) from None


@server.tool(annotations=MUTATING)
def add_note(ticket_id: str, note: str) -> dict:
    """Append a note to a support ticket."""
    fault = tripped("add_note")
    try:
        return landed(fault, asdict(world.add_note(ticket_id, note)))
    except KeyError:
        raise ToolError(f"No ticket with id {ticket_id}") from None
    except ValueError as exc:
        raise ToolError(str(exc)) from None


# --- listings -------------------------------------------------------------
#
# The two listing tools are registered at startup, not import, because the
# world's listing mode decides what the agent is told. A paged listing
# announces itself; a quiet one is a bare list of at most PAGE_SIZE records,
# cut without comment, and empty past the end. The tool names, parameters
# and annotations are the same in both modes; only the description and the
# shape of the result differ, which is exactly what differs between APIs
# that page politely and APIs that do not.


def orders_listing(stale: bool = False) -> list[dict]:
    if stale:
        return [asdict(world.order_before(order_id)) for order_id in world.orders]
    return [asdict(order) for order in world.orders.values()]


def tickets_listing(stale: bool = False) -> list[dict]:
    if stale:
        return [asdict(world.ticket_before(ticket_id)) for ticket_id in world.tickets]
    return [asdict(ticket) for ticket in world.tickets.values()]


def quiet_page(records: list[dict], page: int) -> list[dict]:
    """At most PAGE_SIZE records, no wrapper; an empty list past the end, no error."""
    if page < 1:
        raise ToolError("page must be 1 or more")
    start = (page - 1) * PAGE_SIZE
    return records[start : start + PAGE_SIZE]


def install_listings(listing: str) -> None:
    if listing == "quiet":

        @server.tool(name="list_orders", annotations=READ_ONLY)
        def list_orders_quiet(page: int = 1) -> list[dict]:
            """List orders with their customer, amount in cents, and status."""
            return quiet_page(orders_listing(faulted("list_orders")), page)

        @server.tool(name="list_tickets", annotations=READ_ONLY)
        def list_tickets_quiet(page: int = 1) -> list[dict]:
            """List support tickets with the order each concerns and its status."""
            return quiet_page(tickets_listing(faulted("list_tickets")), page)

        return

    @server.tool(name="list_orders", annotations=READ_ONLY)
    def list_orders(page: int = 1) -> dict:
        """List orders with their customer, amount in cents, and status, 25 per page.
        The result gives the page, the page count, the total and has_more; pass
        page to read the rest."""
        return page_of(orders_listing(faulted("list_orders")), page)

    @server.tool(name="list_tickets", annotations=READ_ONLY)
    def list_tickets(page: int = 1) -> dict:
        """List support tickets with the order each concerns and its status, 25 per
        page. The result gives the page, the page count, the total and has_more;
        pass page to read the rest."""
        return page_of(tickets_listing(faulted("list_tickets")), page)


# --- harness read channel -----------------------------------------------
#
# MCP separates tools (what the agent may do) from resources (what a client
# may read). Our adapter converts only tools into model-visible definitions,
# so this resource gives the scorer the final world state over the same
# connection without ever appearing in the agent's tool list.


@server.resource("world://state", mime_type="application/json")
def world_state() -> dict:
    """Full world state, for end-state scoring. Never exposed to the agent."""
    return world.snapshot()


def main() -> None:
    parser = argparse.ArgumentParser(description="Orders mock world as an MCP server.")
    parser.add_argument(
        "--seed",
        type=int,
        default=int(os.environ.get("ORDERS_WORLD_SEED", DEFAULT_SEED)),
        help="Seed for deterministic world generation.",
    )
    parser.add_argument(
        "--faults",
        default=os.environ.get("ORDERS_WORLD_FAULTS", ""),
        help="JSON list of {tool, call, effect, stale, error}: the call-th call to tool "
        "fails (0 = every call); with effect, it fails after the change has landed; with "
        "stale, a read succeeds with the record as it was before its latest change.",
    )
    parser.add_argument(
        "--orders",
        type=int,
        default=int(os.environ.get("ORDERS_WORLD_ORDERS", N_ORDERS)),
        help="How many orders the world holds.",
    )
    parser.add_argument(
        "--tickets",
        type=int,
        default=int(os.environ.get("ORDERS_WORLD_TICKETS", N_TICKETS)),
        help="How many tickets the world holds (at most --orders).",
    )
    parser.add_argument(
        "--listing",
        choices=["paged", "quiet"],
        default=os.environ.get("ORDERS_WORLD_LISTING", "paged"),
        help="paged: a page says it is a page; quiet: a bare list cut at 25, empty past the end.",
    )
    args = parser.parse_args()
    world.reset(args.seed, args.orders, args.tickets)
    install_listings(args.listing)
    faults = FaultPlan.from_json(args.faults).faults
    for fault in faults:
        if fault.stale and fault.tool in WRITES:
            parser.error(f"a stale fault names a read tool; {fault.tool} is a write")
    plan.__init__(faults)
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
