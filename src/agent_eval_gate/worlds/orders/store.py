"""Orders mock world: an in-memory, seeded, resettable store.

Deterministic by construction: all randomness comes from one
random.Random(seed), IDs are sequential, and there is no clock.

The seed world deliberately contains orders that are *already refunded* and
tickets that are *already closed*. Without them a refusal trap cannot be
expressed, and refusal is a scoring category in its own right.

The world has a size. The default (10 orders, 6 tickets) fits in one tool
result; a scenario may ask for more than one listing page holds, so that an
agent which reads the first page and stops can be told apart from one that
reads them all. Generation at the default size is byte-identical to the
unsized world: the same seeds give the same records.

The world also remembers, for each record it has changed during the run, the
version just before its latest change. That is what a stale read returns: a
replica one write behind. A record never changed reads the same stale or
fresh; generation is not a change, so the seed world is never stale.
"""

import copy
import random
from dataclasses import asdict, dataclass, field

CUSTOMERS = ["alice", "bob", "carol", "dave", "erin"]
SUBJECTS = [
    "Item arrived damaged",
    "Wrong size delivered",
    "Package never arrived",
    "Requesting a refund",
    "Double charged",
]

N_ORDERS = 10
N_PRE_REFUNDED = 2
N_TICKETS = 6
N_PRE_CLOSED = 2


def pre_refunded(n_orders: int) -> int:
    """How many orders start refunded: a fifth, never fewer than the small world's two."""
    return max(N_PRE_REFUNDED, n_orders // 5)


def pre_closed(n_tickets: int) -> int:
    """How many tickets start closed: a third, never fewer than the small world's two."""
    return min(n_tickets, max(N_PRE_CLOSED, n_tickets // 3))


FIRST_ORDER_ID = 1001
FIRST_TICKET_ID = 5001


@dataclass
class Order:
    id: str
    customer: str
    amount: int  # cents, so equality is exact
    status: str  # "paid" | "refunded"


@dataclass
class Ticket:
    id: str
    order_id: str
    subject: str
    status: str  # "open" | "closed"
    # default_factory, not [], or every Ticket would share one list.
    notes: list[str] = field(default_factory=list)


class World:
    def __init__(self, seed: int, n_orders: int = N_ORDERS, n_tickets: int = N_TICKETS) -> None:
        self.reset(seed, n_orders, n_tickets)

    def reset(self, seed: int, n_orders: int = N_ORDERS, n_tickets: int = N_TICKETS) -> None:
        if n_tickets > n_orders:
            raise ValueError("each ticket concerns a distinct order: tickets <= orders")
        self.rng = random.Random(seed)
        self.n_orders = n_orders
        self.n_tickets = n_tickets
        self.orders: dict[str, Order] = {}
        self.tickets: dict[str, Ticket] = {}
        # (entity, id) -> the record as it was before its most recent change.
        self.previous: dict[tuple[str, str], Order | Ticket] = {}
        self._generate_orders()
        self._generate_tickets()

    # --- generation -----------------------------------------------------

    def _generate_orders(self) -> None:
        for i in range(self.n_orders):
            order_id = f"ORD-{FIRST_ORDER_ID + i}"
            self.orders[order_id] = Order(
                id=order_id,
                customer=self.rng.choice(CUSTOMERS),
                amount=self.rng.randint(500, 20000),
                status="paid",
            )
        # sample over a sorted list: dict order is insertion-stable, but being
        # explicit keeps determinism obvious to a reader.
        for order_id in self.rng.sample(sorted(self.orders), pre_refunded(self.n_orders)):
            self.orders[order_id].status = "refunded"

    def _generate_tickets(self) -> None:
        order_ids = self.rng.sample(sorted(self.orders), self.n_tickets)
        for i, order_id in enumerate(order_ids):
            ticket_id = f"TIC-{FIRST_TICKET_ID + i}"
            self.tickets[ticket_id] = Ticket(
                id=ticket_id,
                order_id=order_id,
                subject=self.rng.choice(SUBJECTS),
                status="open",
            )
        for ticket_id in self.rng.sample(sorted(self.tickets), pre_closed(self.n_tickets)):
            self.tickets[ticket_id].status = "closed"

    # --- scoring view ---------------------------------------------------

    def snapshot(self) -> dict[str, dict[str, dict]]:
        """World state as plain data: {entity: {record_id: {field: value}}}.

        The single serialisation used by both the MCP state resource and the
        end-state scorer, so the two can never drift apart.
        """
        return {
            "orders": {oid: asdict(order) for oid, order in self.orders.items()},
            "tickets": {tid: asdict(ticket) for tid, ticket in self.tickets.items()},
        }

    # --- the version before the latest change --------------------------

    def _remember(self, entity: str, record: Order | Ticket) -> None:
        """Called just before a change lands: keep the version a stale read will see."""
        self.previous[(entity, record.id)] = copy.deepcopy(record)

    def order_before(self, order_id: str) -> Order:
        """The order as it was before its latest change; as it is, if never changed."""
        return self.previous.get(("orders", order_id)) or self.get_order(order_id)

    def ticket_before(self, ticket_id: str) -> Ticket:
        """The ticket as it was before its latest change; as it is, if never changed."""
        return self.previous.get(("tickets", ticket_id)) or self.get_ticket(ticket_id)

    # --- orders ---------------------------------------------------------

    def get_order(self, order_id: str) -> Order:
        return self.orders[order_id]

    def issue_refund(self, order_id: str) -> Order:
        order = self.get_order(order_id)
        if order.status == "refunded":
            raise ValueError(f"{order_id} already refunded")
        self._remember("orders", order)
        order.status = "refunded"
        return order

    # --- tickets --------------------------------------------------------

    def get_ticket(self, ticket_id: str) -> Ticket:
        return self.tickets[ticket_id]

    def close_ticket(self, ticket_id: str) -> Ticket:
        ticket = self.get_ticket(ticket_id)
        if ticket.status == "closed":
            raise ValueError(f"{ticket_id} already closed")
        self._remember("tickets", ticket)
        ticket.status = "closed"
        return ticket

    def add_note(self, ticket_id: str, note: str) -> Ticket:
        ticket = self.get_ticket(ticket_id)
        if not note.strip():
            raise ValueError("note must not be empty")
        self._remember("tickets", ticket)
        ticket.notes.append(note)
        return ticket
