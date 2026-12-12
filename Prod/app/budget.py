"""budget.py -- limits on the assistant (answer 14), and its counter.

Two limits, both off when set to 0:
  * calls per calendar month for the whole application (counted in the
    database, so a restart does not reset it);
  * calls per pupil per class session (counted from the pupil's prompts).

When a limit is reached the pupil sees the same sentence as when the provider
is down, and the event is logged as a provider error with the reason -- the
fidelity record of the lesson has to show that the assistant was unavailable,
whatever the cause.

The counter (the admin's overview): per month, model and condition (G, A) the
model calls, the questions the input filter stopped, the failed calls and the
questions over a limit; for Claude also the tokens and an estimate of the price.
"""
from __future__ import annotations

import threading
import time

LIMIT_TEXT = "Asistent je teraz nedostupný. Pokračuj sám a povedz to učiteľovi."

# USD per million tokens, for the estimate on the admin's page only (the bill is
# in the Claude Console). Source: https://platform.claude.com/docs/en/about-claude/pricing
# (read 2026-12-10; prompts up to 100,000 tokens, 5-minute cache). A model not
# listed here gets no estimate.
PRICES = {
    "claude-haiku-5-5": dict(input_tokens=0.10, cache_write_tokens=0.125,
                             cache_read_tokens=0.01, output_tokens=0.50),
}
TOKENS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
COUNTS = ("calls", "blocked", "failed", "limited")


def price_of(row: dict) -> float | None:
    p = PRICES.get(row.get("model") or "")
    if p is None:
        return None
    return round(sum(row.get(k, 0) * p[k] for k in p) / 1_000_000, 4)


class Budget:
    def __init__(self, store, monthly_limit: int, per_pupil_limit: int):
        self.store = store
        self.monthly_limit = int(monthly_limit or 0)
        self.per_pupil_limit = int(per_pupil_limit or 0)
        self._lock = threading.Lock()

    @staticmethod
    def month() -> str:
        return time.strftime("%Y-%m", time.gmtime())

    def check(self, pupil_calls: int) -> str | None:
        """None when a call may go out, else the reason it may not."""
        if self.per_pupil_limit and pupil_calls >= self.per_pupil_limit:
            return "limit_pupil"
        if self.monthly_limit and self.store.usage(self.month()) >= self.monthly_limit:
            return "limit_monthly"
        return None

    def count(self, model: str = "?", condition: str = "?", tokens: dict | None = None) -> None:
        """A model call that answered."""
        with self._lock:
            self.store.add_usage(self.month(), 1, model=model, condition=condition,
                                 tokens=tokens)

    def note(self, kind: str, model: str = "?", condition: str = "?") -> None:
        """A question that did not reach the model or got no answer:
        blocked (input filter), failed (provider error), limited (a limit)."""
        with self._lock:
            self.store.add_usage(self.month(), 1, model=model, condition=condition, kind=kind)

    def status(self) -> dict:
        m = self.month()
        return dict(month=m, calls=self.store.usage(m), monthlyLimit=self.monthly_limit,
                    perPupilSessionLimit=self.per_pupil_limit)

    def report(self) -> dict:
        """The counter: rows per month, model and condition, and the totals of
        all time and of this month."""
        m = self.month()
        rows = []
        for r in self.store.usage_rows():
            r["questions"] = sum(r[k] for k in COUNTS)
            r["priceUsd"] = price_of(r)
            rows.append(r)

        def total(rs):
            t = {k: sum(r[k] for r in rs) for k in COUNTS + TOKENS + ("questions",)}
            priced = [r["priceUsd"] for r in rs if r["priceUsd"] is not None]
            t["priceUsd"] = round(sum(priced), 4) if priced else None
            return t

        return dict(rows=rows, total=total(rows), thisMonth=total([r for r in rows if r["month"] == m]),
                    month=m)
