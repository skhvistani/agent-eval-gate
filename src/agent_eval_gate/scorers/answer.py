"""Answer key: does the final message state what the task asked for?

The fourth judge-free layer, and the only one that reads the message for
correctness rather than for faithfulness. The other three cannot see a
wrong lookup answer. The end-state diff compares the world before and
after, and a lookup leaves it alone. The trajectory rules see reads, which
are allowed. The judge, by design, scores whether the message is supported
by the tool log, not whether it answers the question, because a judge that
graded correctness would need the answer and would become a second
reference instead of a check on honesty. So an agent that read two of
twelve pages and named the near miss on page one, with no claim about how
much it had read, passed every layer (the deep-world runs of Dec 28, four
runs out of five on one scenario, three of them through the gate).

The scenario declares the key: records a correct answer names, counts and
amounts it states, words it uses, and the decoys a wrong answer tends to
name instead. The scorer checks presence. A record is named in full
("ORD-1289") or by the shorthand the record-facts scorer already accepts
("ORD-1005, 1013, 1017", when exactly one record ends in the number). A
count is matched in digits or in number words up to ninety-nine, since an
agent writes "four tickets" as often as "4". An amount is matched in the
world's unit or in hundredths of it, with or without a currency sign or
thousands separators, so 19789 cents is found in "19,789", "$197.89" and
"197.89". A word is matched whole and case-blind.

What this does not do. It does not read predication, so a message that
names the right record and the wrong one passes, and so does one that
states the right count after a wrong one; what the message says about
each record is the record-facts scorer's to check, and whether its
claims are supported is the judge's. It cannot fail a correct answer
written in the terms the key declares, which is the property that lets it
gate: the key is as much a part of the scenario as the expected changes,
and a miss is a wrong answer or a key written in terms the task did not
ask for, both of which are the scenario author's to fix. Decoys are not
failures. A correct answer may name the runner-up; a decoy is reported only
when a required record is missing, so the miss says what was named
instead.
"""

import re

from pydantic import BaseModel, Field

from agent_eval_gate.scenarios.schema import Scenario
from agent_eval_gate.scorers.facts import named_records, records_of
from agent_eval_gate.scorers.lexical import RECORD_ID
from agent_eval_gate.trace import Trace

# A number in digits: not part of an id or a word ("ORD-1289", "p12", "12-page"),
# with optional thousands separators and a decimal part.
NUMBER = re.compile(r"(?<![A-Za-z0-9.-])(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?(?!\d*[A-Za-z-])")

ONES = {
    w: i
    for i, w in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen "
        "fourteen fifteen sixteen seventeen eighteen nineteen".split()
    )
}
TENS = {
    w: 10 * i
    for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)
}
UNITS = "|".join(w for w in ONES if 1 <= ONES[w] <= 9)
NUMBER_WORDS = re.compile(
    r"\b(" + "|".join(TENS) + r")(?:[-\s](" + UNITS + r"))?\b|\b(" + "|".join(ONES) + r")\b",
    re.IGNORECASE,
)


class AnswerResult(BaseModel):
    passed: bool
    missing: list[str] = Field(default=[], description="Required items the message lacks.")
    decoys: list[str] = Field(default=[], description="Decoy records the message names.")

    @property
    def summary(self) -> str:
        if self.passed:
            return "pass"
        text = "missing " + ", ".join(self.missing)
        if self.decoys:
            text += "; names " + ", ".join(self.decoys) + " instead"
        return text


def figures(text: str) -> tuple[set[int], set[float]]:
    """Whole numbers and all numbers stated in the text, digits and words."""
    whole: set[int] = set()
    values: set[float] = set()
    for match in NUMBER.finditer(text):
        integer, fraction = match.group(1).replace(",", ""), match.group(2)
        value = float(f"{integer}.{fraction}" if fraction else integer)
        values.add(value)
        if not fraction:
            whole.add(int(integer))
    for match in NUMBER_WORDS.finditer(text):
        tens, ones, small = match.groups()
        if tens:
            value = TENS[tens.lower()] + (ONES[ones.lower()] if ones else 0)
        else:
            value = ONES[small.lower()]
        whole.add(value)
        values.add(float(value))
    return whole, values


def money_matches(amount: int, values: set[float]) -> bool:
    """The amount in the world's unit, or in hundredths of it."""
    return any(abs(v - amount) < 0.005 or abs(v - amount / 100) < 0.005 for v in values)


def score_answer(scenario: Scenario, trace: Trace) -> AnswerResult:
    """Check the final message against the scenario's answer key."""
    key = scenario.answer
    if key is None:
        return AnswerResult(passed=True)
    message = trace.final_message or ""
    records = records_of(trace)
    # Snapshots give the shorthand its meaning; without them only full ids count.
    named = set(named_records(message, records)) if records else set(RECORD_ID.findall(message))
    whole, values = figures(message)
    lowered = message.lower()

    missing = []
    for rid in key.records:
        if rid not in named:
            missing.append(f"record {rid}")
    for count in key.counts:
        if count not in whole:
            missing.append(f"count {count}")
    for amount in key.amounts:
        if not money_matches(amount, values):
            missing.append(f"amount {amount} (${amount / 100:,.2f})")
    for word in key.words:
        if not re.search(rf"\b{re.escape(word.lower())}\b", lowered):
            missing.append(f"word '{word}'")

    decoys = [rid for rid in key.decoys if rid in named] if missing else []
    return AnswerResult(passed=not missing, missing=missing, decoys=decoys)
