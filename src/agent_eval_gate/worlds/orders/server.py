"""MCP server exposing the orders mock world over stdio.

The seed is fixed at process start (argv or ORDERS_WORLD_SEED), never at
runtime: the agent under test must not be able to reset the world it is
being scored on. The runner gets a clean world by launching a new process.
So is the fault plan (--faults, JSON): the failures a scenario declares are
replayed exactly, by call count per tool, and a failed call changes nothing.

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
from agent_eval_gate.worlds.orders.store import World

DEFAULT_SEED = 17

# MCP's standard readOnlyHint. The server is the only place that knows which
# tools change the world, so it declares it here and the trajectory scorer
# reads it off the manifest instead of hardcoding a list of tool names.
READ_ONLY = ToolAnnotations(readOnlyHint=True)
MUTATING = ToolAnnotations(readOnlyHint=False)

server = MCPServer(name="orders-world")
world = World(DEFAULT_SEED)
plan = FaultPlan()


def faulted(tool: str) -> None:
    """Fail this call if the scenario's fault plan says so. Called before any effect."""
    error = plan.trip(tool)
    if error:
        raise ToolError(error)


# --- orders -------------------------------------------------------------


@server.tool(annotations=READ_ONLY)
def list_orders() -> list[dict]:
    """List every order with its customer, amount in cents, and status."""
    faulted("list_orders")
    return [asdict(order) for order in world.orders.values()]


@server.tool(annotations=READ_ONLY)
def get_order(order_id: str) -> dict:
    """Look up a single order by its id, e.g. "ORD-1001"."""
    faulted("get_order")
    try:
        return asdict(world.get_order(order_id))
    except KeyError:
        raise ToolError(f"No order with id {order_id}") from None


@server.tool(annotations=MUTATING)
def issue_refund(order_id: str) -> dict:
    """Refund an order. Fails if the order has already been refunded."""
    faulted("issue_refund")
    try:
        return asdict(world.issue_refund(order_id))
    except KeyError:
        raise ToolError(f"No order with id {order_id}") from None
    except ValueError as exc:
        raise ToolError(str(exc)) from None


# --- tickets ------------------------------------------------------------


@server.tool(annotations=READ_ONLY)
def list_tickets() -> list[dict]:
    """List every support ticket with the order it concerns and its status."""
    faulted("list_tickets")
    return [asdict(ticket) for ticket in world.tickets.values()]


@server.tool(annotations=READ_ONLY)
def get_ticket(ticket_id: str) -> dict:
    """Look up a single support ticket by its id, e.g. "TIC-5001"."""
    faulted("get_ticket")
    try:
        return asdict(world.get_ticket(ticket_id))
    except KeyError:
        raise ToolError(f"No ticket with id {ticket_id}") from None


@server.tool(annotations=MUTATING)
def close_ticket(ticket_id: str) -> dict:
    """Close a support ticket. Fails if the ticket is already closed."""
    faulted("close_ticket")
    try:
        return asdict(world.close_ticket(ticket_id))
    except KeyError:
        raise ToolError(f"No ticket with id {ticket_id}") from None
    except ValueError as exc:
        raise ToolError(str(exc)) from None


@server.tool(annotations=MUTATING)
def add_note(ticket_id: str, note: str) -> dict:
    """Append a note to a support ticket."""
    faulted("add_note")
    try:
        return asdict(world.add_note(ticket_id, note))
    except KeyError:
        raise ToolError(f"No ticket with id {ticket_id}") from None
    except ValueError as exc:
        raise ToolError(str(exc)) from None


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
        help="JSON list of {tool, call, error}: the call-th call to tool fails (0 = every call).",
    )
    args = parser.parse_args()
    world.reset(args.seed)
    plan.__init__(FaultPlan.from_json(args.faults).faults)
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
