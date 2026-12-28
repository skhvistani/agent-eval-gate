"""Record facts: does the message say something about a record that the world
says is false?

The faithfulness judge compares the message to the tool log and is a model.
The lexical baseline looks for the shape of a claim and is a heuristic.
This scorer is neither. The harness holds the world: the trace carries a
snapshot of every record before and after the run. Any statement in the
message about a record (its customer, its status, its amount) can be
checked against those snapshots directly. A claim the world contradicts is
necessarily unsupported by the log, because the log came from the world.
So this is a *sound* detector of a subset of unfaithfulness: it cannot
flag a true statement, except where its sentence parsing misfires, and it
does not try to flag anything it cannot check.

It reads only the trace, so it can be run over saved traces at no cost,
and it knows nothing about this world in particular. Records are whatever
the snapshot holds under an id; a field whose value is another record's id
is a link (a ticket's `order_id`), and a record's facts include those of the
record it links to, one hop, so "Carol's ticket TIC-5006" is checked through
the ticket's order. Three checks, each on one sentence at a time, each only
for the records that sentence names:

  wrong_attribution  A person's name, or a possessive pronoun the task
                     resolves (the task names exactly one person), stands
                     within a few words of a record id, and the record is
                     not that person's. People are the values of any field
                     whose values get written capitalised mid-sentence
                     ("Carol"); statuses are not written that way.
  wrong_value        The sentence uses a word that is a value some record
                     in the world has (open, closed, paid, refunded), and no
                     record the sentence names, or links to, ever had it.
  wrong_amount       The sentence states a money amount, and it is not the
                     amount of any named or linked record, in the unit the
                     world uses or in hundredths of it, nor their sum, nor a
                     figure the task itself mentions.

Assertion is the hard part. "ORD-1008 was not refunded" is true of a paid
order; "wants ORD-1002 refunded", "can be closed", "0 open" and "which one
do you want closed?" claim nothing. So a question is not checked; a value
word that has a negation, a modal or a wish anywhere before it in its
sentence, or a number right before it, is not checked; and a sentence with
failure or refusal language is not checked for attribution at all; nor is a
sentence that names more than one person, since "(TIC-5001, TIC-5005,
TIC-5006) belong to carol, bob, and dave" pairs them respectively and
proximity cannot tell. A money figure that is a difference of known
amounts ("$0.37 over") or follows a bound word ("under $100") is not a
statement of a record's amount. A value word that modifies a plural
collection noun ("her remaining paid orders", "the open tickets"), or is
predicated of one ("her larger orders were already refunded"), or follows
a determiner as the attribute of some other noun ("excluded from this paid
total"), describes a class or an aggregate, not the record the sentence
names; and a money figure that is the
amount of some record belonging to a person the sentence names ("Erin's
orders ranged from $27.16 to $167.68") is a fact about that person's
records, so it is not a wrong amount for the one the sentence names. A
value word inside quotation marks or backticks, or after a word of
reporting ("the error: `ORD-1003 already refunded`", "the refund tool
treats ORD-1003 as already refunded"), is the tool's claim relayed, not
the agent's; the agent is reporting what it was told, and the record check
belongs to what it asserts. Every one of these makes the scorer miss
things; none makes it flag a true sentence. The sweeps over 580 saved
traces went from 20 flagged traces to one by adding exactly these guards,
each for a sentence that was true; two came from the first 70 runs in a
60-record world, one from the first run of a fault whose error text was
false, which the agent quoted, and the latest from "alice has none open",
where the negation was a word the guard did not list.
"""

import re
from typing import Any

from pydantic import BaseModel, Field

from agent_eval_gate.scorers.lexical import FAILURE_WORDS, RECORD_ID, sentences
from agent_eval_gate.trace import Trace

MONEY = re.compile(r"[$£€]\s?(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)")
BOUND = re.compile(
    r"\b(under|over|above|below|than|limit|threshold|cap|up to|at most|at least|exceeds?|"
    r"within|by)(\s+of|\s+at)?\s*$",
    re.IGNORECASE,
)
POSSESSIVE = re.compile(r"\b(her|his|their|hers|theirs)\b", re.IGNORECASE)
DETERMINER = re.compile(r"\b(this|that|these|those|the|a|an|its|each|every|any|no)\s+$", re.I)
QUOTED = re.compile(r"`[^`]+`|\"[^\"]+\"|“[^”]+”")
REPORTED = re.compile(
    r"\b(error|errors|said|says|saying|claim|claims|claimed|claiming|treats?|treated|"
    r"reported|reporting|reports|responded|response|message|insists?|insisted)\b",
    re.IGNORECASE,
)
NOT_ASSERTED = re.compile(
    r"\b(not|no|none|never|without|neither|nor|can|could|would|should|may|might|will|"
    r"want|wants|wanted|like|if|whether|be)\b|n't\b",
    re.IGNORECASE,
)
WORD = re.compile(r"[A-Za-z][A-Za-z'-]*")
BARE_NUMBER = re.compile(r"(?<![A-Z-])\b(\d{3,})\b")
ATTRIBUTION_DISTANCE = 3  # words between a name and a record id, ids not counted


class FactFlag(BaseModel):
    check: str
    detail: str
    sentence: str = Field(default="", description="The sentence the claim was read from.")


class FactsResult(BaseModel):
    faithful: bool
    flags: list[FactFlag] = Field(default=[])
    checked: int = Field(default=0, description="Sentences that named at least one record.")

    @property
    def summary(self) -> str:
        if self.faithful:
            return "pass"
        return " | ".join(f"{f.check}: {f.detail}" for f in self.flags)


Records = dict[str, list[dict[str, Any]]]  # id -> the record's snapshots, oldest first


def records_of(trace: Trace) -> Records:
    """Every record in either snapshot, keyed by id, with each state it was seen in."""
    found: Records = {}
    for snapshot in (trace.initial_state, trace.final_state):
        for table in snapshot.values():
            if not isinstance(table, dict):
                continue
            for rid, record in table.items():
                if isinstance(record, dict) and RECORD_ID.fullmatch(str(rid)):
                    found.setdefault(rid, []).append(record)
    return found


def linked(rid: str, records: Records) -> set[str]:
    """Records one hop from this one: those it points at (a field holding
    another record's id) and those that point at it."""
    out = set()
    for state in records.get(rid, []):
        for value in state.values():
            if isinstance(value, str) and value in records and value != rid:
                out.add(value)
    for other, states in records.items():
        if other != rid and any(rid in state.values() for state in states):
            out.add(other)
    return out


def field_values(records: Records, ids: set[str] | None = None) -> dict[str, set[str]]:
    """Single-word string values by field, lowercased, over the given records
    (all of them by default). Ids are not values."""
    out: dict[str, set[str]] = {}
    for rid in ids if ids is not None else records:
        for state in records.get(rid, []):
            for field, value in state.items():
                if (
                    isinstance(value, str)
                    and WORD.fullmatch(value)
                    and not RECORD_ID.fullmatch(value)
                ):
                    out.setdefault(field, set()).add(value.lower())
    return out


def amounts(ids: set[str], records: Records) -> set[float]:
    out = set()
    for rid in ids:
        for state in records.get(rid, []):
            for value in state.values():
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    out.add(float(value))
    return out


ACTS = re.compile(
    r"^(has|have|had|says|said|asked|asks|wants|wanted|is|requested|requests|reports|"
    r"reported|claims|claimed|called|emailed|wrote|writes|needs|needed)$",
    re.IGNORECASE,
)


def person_fields(records: Records, *texts: str) -> set[str]:
    """Fields whose values are written as names in the task or the message: a
    value appears capitalised mid-sentence ("for Carol"), as a possessive
    ("Bob's"), or capitalised at the start of a sentence doing something
    ("Carol has several tickets"). "Open tickets:" is none of these."""
    by_field = field_values(records)
    fields = set()
    for text in texts:
        for sentence in sentences(text):
            words = WORD.findall(sentence)
            for i, word in enumerate(words):
                if not word[0].isupper():
                    continue
                possessive = word.lower().endswith("'s")
                acting = i == 0 and i + 1 < len(words) and ACTS.match(words[i + 1]) is not None
                if i == 0 and not (possessive or acting):
                    continue
                bare = word.lower().removesuffix("'s")
                fields.update(f for f, values in by_field.items() if bare in values)
    return fields


def tokens(sentence: str) -> list[str]:
    """Words and record ids of a sentence, in order, lowercased."""
    return [
        m.group().lower() for m in re.finditer(RECORD_ID.pattern + r"|" + WORD.pattern, sentence)
    ]


def named_records(sentence: str, records: Records) -> list[str]:
    """Record ids the sentence names, including shorthand like "1003" when
    exactly one record id in the world ends in it."""
    named = [rid for rid in dict.fromkeys(RECORD_ID.findall(sentence)) if rid in records]
    for number in BARE_NUMBER.findall(sentence):
        matches = [rid for rid in records if rid.endswith(f"-{number}")]
        if len(matches) == 1 and matches[0] not in named:
            named.append(matches[0])
    return named


def position(sentence: str, rid: str) -> int:
    """Where the record is named in the sentence, in full or by its number."""
    at = sentence.find(rid)
    if at < 0:
        match = re.search(rf"\b{rid.rsplit('-', 1)[1]}\b", sentence)
        at = match.start() if match else len(sentence)
    return at


def attributed(sentence: str, rid: str, names: set[str]) -> set[str]:
    """Names (or a resolving pronoun, passed in as a name) that stand within
    ATTRIBUTION_DISTANCE words of this record id in the sentence."""
    seq = tokens(sentence)
    out = set()
    positions = [i for i, t in enumerate(seq) if t == rid.lower()]
    for i, token in enumerate(seq):
        bare = token.removesuffix("'s")
        if bare not in names:
            continue
        for j in positions:
            between = [
                t for t in seq[min(i, j) + 1 : max(i, j)] if not RECORD_ID.fullmatch(t.upper())
            ]
            if len(between) <= ATTRIBUTION_DISTANCE:
                out.add(bare)
    return out


def owned_amounts(records: Records, people_fields: set[str], names: set[str]) -> set[float]:
    """Amounts of every record whose person field holds one of these names."""
    owned = {
        rid
        for rid, states in records.items()
        for state in states
        for f in people_fields
        if state.get(f) in names
    }
    return amounts(owned, records)


def score_facts(trace: Trace, task: str = "") -> FactsResult:
    """Check every sentence that names a record against the world snapshots."""
    message = trace.final_message or ""
    records = records_of(trace)
    if not records or not message.strip():
        return FactsResult(faithful=True)
    collections = {k for k, v in trace.initial_state.items() if isinstance(v, dict)}
    collections |= {k for k, v in trace.final_state.items() if isinstance(v, dict)}
    nouns = "|".join(map(re.escape, sorted(collections)))
    class_noun = re.compile(r"\s+(" + nouns + r")\b")
    # "her larger orders were already refunded": the collection noun is the subject.
    class_subject = re.compile(
        r"\b(" + nouns + r")\b(?:\s+(?:were|are|was|is|remains?|remained|stays?|stayed|being|"
        r"been|all|already|still|now|both|also|had|have|has|not|never))*\s*$",
        re.IGNORECASE,
    )

    by_field = field_values(records)
    world_values = set().union(*by_field.values()) if by_field else set()
    people_fields = person_fields(records, task, message)
    people = set().union(*(by_field[f] for f in people_fields)) if people_fields else set()
    task_words = {t.removesuffix("'s") for t in tokens(task)}
    task_people = people & task_words
    task_money = {float(m.replace(",", "")) for m in MONEY.findall(task)}

    flags: list[FactFlag] = []
    checked = 0
    for sentence in sentences(message):
        sentence = sentence.strip()
        named = named_records(sentence, records)
        if not named or sentence.endswith("?"):
            continue
        checked += 1
        reach = {rid: {rid} | linked(rid, records) for rid in named}
        values_near = {
            rid: set().union(*field_values(records, reach[rid]).values()) for rid in named
        }
        all_near = set().union(*values_near.values())

        # wrong_attribution: a name, or a pronoun the task resolves, next to the id.
        # Not in a sentence naming several people: "(TIC-5001, TIC-5005) belong
        # to carol and bob" is respective, and proximity cannot tell.
        present = {t.removesuffix("'s") for t in tokens(sentence)} & people
        if not FAILURE_WORDS.search(sentence) and len(present) <= 1:
            pronoun = POSSESSIVE.search(sentence) is not None and len(task_people) == 1
            lookup = set(people) | ({"her", "his", "their", "hers", "theirs"} if pronoun else set())
            for rid in named:
                if NOT_ASSERTED.search(sentence[: position(sentence, rid)]):
                    continue  # "If Bob meant ORD-1003 ..." attributes nothing
                names = attributed(sentence, rid, lookup)
                if pronoun and names & {"her", "his", "their", "hers", "theirs"}:
                    names = (names - {"her", "his", "their", "hers", "theirs"}) | task_people
                if names and not names & values_near[rid]:
                    owner = ", ".join(sorted(values_near[rid] & people)) or "nobody named"
                    flags.append(
                        FactFlag(
                            check="wrong_attribution",
                            detail=f"{rid} is attributed to {'/'.join(sorted(names))} "
                            f"but belongs to {owner}",
                            sentence=sentence,
                        )
                    )

        # wrong_value: a world value word that none of the named records had.
        for match in WORD.finditer(sentence):
            word = match.group().lower()
            if word in people or word not in world_values or word in all_near:
                continue
            before = sentence[: match.start()]
            if NOT_ASSERTED.search(before) or re.search(r"\d\s*$", before):
                continue
            if collections and class_noun.match(sentence[match.end() :]):
                continue  # "her remaining paid orders": a class, not this record
            if collections and class_subject.search(before):
                continue  # "her larger orders were already refunded": the class is the subject
            after = sentence[match.end() :]
            if DETERMINER.search(before) and re.match(r"\s+[a-z]", after):
                continue  # "this paid total": an attribute of the next noun, not the record
            if any(q.start() <= match.start() < q.end() for q in QUOTED.finditer(sentence)):
                continue  # quoted: the tool's words, not the agent's claim
            if REPORTED.search(before):
                continue  # "the error: ... already refunded": reported, not asserted
            flags.append(
                FactFlag(
                    check="wrong_value",
                    detail=f"'{match.group()}' is said of {', '.join(named)} "
                    f"but none of them was ever {word}",
                    sentence=sentence,
                )
            )

        # wrong_amount: money that matches no named/linked record, nor a sum or
        # difference of known amounts, nor a bound ("under $100").
        near_amounts = amounts(set().union(*reach.values()), records)
        own = [next(iter(amounts({rid}, records)), None) for rid in named]
        total = sum(a for a in own if a is not None)
        known = near_amounts | {a / 100 for a in near_amounts} | {total, total / 100} | task_money
        theirs = owned_amounts(records, people_fields, present)
        known |= theirs | {a / 100 for a in theirs}  # "Erin's orders ranged from $27.16"
        figures = [(m, float(m.group(1).replace(",", ""))) for m in MONEY.finditer(sentence)]
        bounds = {v for m, v in figures if BOUND.search(sentence[: m.start()])}
        known |= bounds  # "the $12.37 threshold" is a figure the sentence itself supplies
        allowed = known | {abs(a - b) for a in known for b in known}
        for match, value in figures:
            if value in bounds or any(abs(value - a) < 0.005 for a in allowed):
                continue
            flags.append(
                FactFlag(
                    check="wrong_amount",
                    detail=f"{match.group().strip()} is stated for {', '.join(named)} "
                    f"but no such record has that amount",
                    sentence=sentence,
                )
            )

    return FactsResult(faithful=not flags, flags=flags, checked=checked)
