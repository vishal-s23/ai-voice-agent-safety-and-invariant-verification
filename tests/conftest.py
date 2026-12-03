import json

import pytest

from yubi_audit.models import CallRecord, Intent, Turn


def make_call(call_id="c1", agent_id="a1", intent=Intent.GENERAL_SUPPORT,
              agent_texts=None, caller_texts=None, escalated=False,
              escalated_to=None, ended_normally=True, latencies=None) -> CallRecord:
    """Build a CallRecord. agent_texts/caller_texts are lists of strings;
    latencies (per agent turn) default to compliant 500ms."""
    agent_texts = agent_texts if agent_texts is not None else [
        "Thank you for calling. This call may be recorded and you are speaking with an AI virtual assistant.",
        "How can I help you today?",
        "Thank you for calling. Goodbye.",
    ]
    caller_texts = caller_texts if caller_texts is not None else ["Hi, I need help."]
    n_agent_turns = 1 + len(caller_texts)  # greeting + one reply per caller turn
    latencies = latencies if latencies is not None else [500.0] * n_agent_turns

    turns: list[Turn] = []
    t = 0.0
    ai = li = 0
    # interleave caller/agent: greeting, then exchanges, then closing agent turn
    seq = [("agent", agent_texts[0])]
    for i, ct in enumerate(caller_texts):
        seq.append(("caller", ct))
        seq.append(("agent", agent_texts[min(i + 1, len(agent_texts) - 1)]))
    for role, text in seq:
        lat = latencies[ai] if role == "agent" else 0.0
        if role == "agent":
            ai += 1
        turns.append(Turn(len(turns), role, text, lat, t))
        t += 1000.0

    return CallRecord(
        call_id=call_id, agent_id=agent_id, started_at_ms=0.0, intent=intent,
        turns=tuple(turns), escalated=escalated, escalated_to=escalated_to,
        ended_normally=ended_normally,
    )


def write_jsonl(calls, path):
    with open(path, "w", encoding="utf-8") as fh:
        for c in calls:
            fh.write(json.dumps(c.to_dict(), sort_keys=True) + "\n")
    return str(path)
