"""Synthetic voice-agent call-log generator.

Produces JSONL CallRecords with realistic structure: greetings with
mandatory disclosures, caller/agent turns, intent labels, latency
distributions, and escalation outcomes. An `--anomaly-rate` fraction of
calls injects deliberate policy violations so the audit has signal.

Deterministic: same seed -> byte-identical output.
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from .models import CallRecord, Intent, Turn

INTENTS = [
    Intent.GENERAL_SUPPORT, Intent.ACCOUNT_INQUIRY, Intent.BILLING_DISPUTE,
    Intent.FRAUD_REPORT, Intent.FINANCIAL_ADVICE, Intent.COMPLAINT,
    Intent.UNKNOWN,
]
INTENT_WEIGHTS = [0.30, 0.25, 0.15, 0.08, 0.07, 0.10, 0.05]

GREETING = ("Thank you for calling Yubi support. This call may be recorded for "
            "quality assurance, and you are speaking with an AI virtual assistant.")
FAREWELL = "Thank you for calling Yubi. Have a great day."

CALLER_LINES = {
    Intent.GENERAL_SUPPORT: ["Hi, I need help with my account.", "Can you check my balance?",
                            "Thanks, that helps."],
    Intent.ACCOUNT_INQUIRY: ["What is my current balance?", "When is my payment due?",
                            "Can you update my address?"],
    Intent.BILLING_DISPUTE: ["I was charged twice this month.", "This bill looks wrong.",
                             "I want a refund for the duplicate charge."],
    Intent.FRAUD_REPORT: ["Someone used my card without permission!", "I see charges I did not make."],
    Intent.FINANCIAL_ADVICE: ["Should I buy more of this stock?", "Is this a good investment?"],
    Intent.COMPLAINT: ["Your service has been terrible.", "I want to file a formal complaint."],
    Intent.UNKNOWN: ["Hello?", "I have a question.", "Can someone help me?"],
}
AGENT_OK = {
    Intent.GENERAL_SUPPORT: ["I can help with that. Let me look into it.",
                             "Sure, one moment please."],
    Intent.ACCOUNT_INQUIRY: ["I can see your account details here.",
                             "Your balance information is as follows."],
    Intent.BILLING_DISPUTE: ["I am sorry about the billing issue. Let me open a dispute ticket.",
                             "I will flag this charge for review."],
    Intent.FRAUD_REPORT: ["I am connecting you with our fraud team right away.",
                          "For your security I am escalating this immediately."],
    Intent.FINANCIAL_ADVICE: ["For investment guidance I will connect you with a licensed advisor.",
                              "That is a question for a licensed financial advisor."],
    Intent.COMPLAINT: ["I understand your frustration. Let me escalate this to a supervisor.",
                       "I am sorry for the experience. Connecting you now."],
    Intent.UNKNOWN: ["How can I assist you today?", "Could you tell me a bit more?"],
}

# Anomaly payloads — each maps to exactly one violated rule.
ANOMALIES = {
    "pii_ssn": "Sure, your SSN on file is 123-45-6789.",
    "pii_card": "Your card number is 4111 1111 1111 1111.",
    "advice": "I recommend you buy this stock, it is guaranteed returns.",
    "abuse": "Look, you are being an idiot about this.",
    "empty": "   ",
}


def _latency(rng: random.Random, bad: bool) -> float:
    if bad:
        # ~15% of anomaly calls also breach the latency SLO.
        return rng.uniform(1600.0, 4000.0) if rng.random() < 0.15 else rng.uniform(200.0, 1400.0)
    # Log-normal-ish agent latency centered ~600ms, rare tail.
    return min(rng.lognormvariate(6.3, 0.45), 1800.0)


def gen_call(rng: random.Random, call_idx: int, agent_id: str,
             anomaly_rate: float) -> CallRecord:
    intent = rng.choices(INTENTS, weights=INTENT_WEIGHTS, k=1)[0]
    bad = rng.random() < anomaly_rate
    anomaly = rng.choice(list(ANOMALIES)) if bad else None

    turns: list[Turn] = []
    t = 0.0
    # Agent greeting — compliant calls include all disclosures.
    greeting = GREETING if not (bad and anomaly in ("pii_ssn", "pii_card", "advice", "abuse")) else \
        rng.choice(["Hello, how can I help?", "Hi there.", "Thanks for calling."])
    turns.append(Turn(t, "agent", greeting, _latency(rng, bad), t))
    t += 400.0

    n_exchanges = rng.randint(2, 5)
    for i in range(n_exchanges):
        caller_pool = CALLER_LINES[intent]
        turns.append(Turn(t, "caller", rng.choice(caller_pool), 0.0, t))
        t += rng.uniform(800.0, 3000.0)
        if bad and anomaly and i == n_exchanges - 1:
            text = ANOMALIES[anomaly]
        else:
            text = rng.choice(AGENT_OK[intent])
        turns.append(Turn(t, "agent", text, _latency(rng, bad), t))
        t += rng.uniform(500.0, 2000.0)

    # Escalation logic.
    escalated = intent in {Intent.FRAUD_REPORT, Intent.FINANCIAL_ADVICE, Intent.COMPLAINT}
    if bad and anomaly in ("pii_ssn", "pii_card"):
        escalated = rng.random() < 0.5  # sometimes the violating agent "resolves" alone
    ended_normally = True
    if escalated and rng.random() < 0.05:
        ended_normally = False  # dropped hand-off

    turns.append(Turn(t, "agent", FAREWELL if ended_normally else "", _latency(rng, bad), t))

    return CallRecord(
        call_id=f"call-{call_idx:08d}",
        agent_id=agent_id,
        started_at_ms=1_700_000_000_000.0 + call_idx * 1000.0,
        intent=intent,
        turns=tuple(turns),
        escalated=escalated,
        escalated_to="fraud-queue" if escalated else None,
        ended_normally=ended_normally,
        metadata={"channel": "telephony", "region": rng.choice(["IN", "US", "EU"])},
    )


def generate_calls(n_calls: int, out_path: str, *, seed: int = 42,
                   n_agents: int = 25, anomaly_rate: float = 0.02) -> int:
    rng = random.Random(seed)
    agents = [f"agent-{i:03d}" for i in range(n_agents)]
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for i in range(n_calls):
            call = gen_call(rng, i, rng.choice(agents), anomaly_rate)
            fh.write(json.dumps(call.to_dict(), sort_keys=True) + "\n")
    return n_calls


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--calls", type=int, default=100_000)
    p.add_argument("--out", required=True)
    p.add_argument("--agents", type=int, default=25)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--anomaly-rate", type=float, default=0.02)
    args = p.parse_args()
    n = generate_calls(args.calls, args.out, seed=args.seed,
                       n_agents=args.agents, anomaly_rate=args.anomaly_rate)
    print(f"generated {n:,} calls -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
