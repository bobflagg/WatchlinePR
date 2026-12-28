"""Budget for one research run (specs/research-agent.md): searches, page fetches and tokens, with a share for each question.

Defaults are Bob's (2026-12-28): 12 searches, 20 fetches, 300,000 tokens (agent and judge calls together). Every tool and
model call asks the budget first and reports what it used; at any cap the run stops, so a cost can never run past a cap.
"""

from __future__ import annotations

from dataclasses import dataclass, field

SEARCHES, FETCHES, TOKENS = 12, 20, 300_000


@dataclass
class Budget:
    max_searches: int = SEARCHES
    max_fetches: int = FETCHES
    max_tokens: int = TOKENS
    searches: int = 0
    fetches: int = 0
    tokens: int = 0

    @property
    def searches_left(self) -> int:
        return max(0, self.max_searches - self.searches)

    @property
    def fetches_left(self) -> int:
        return max(0, self.max_fetches - self.fetches)

    @property
    def tokens_left(self) -> int:
        return max(0, self.max_tokens - self.tokens)

    def spent_out(self) -> str | None:
        """Why nothing more can run (a model call needs tokens and either tool), or None."""
        if self.tokens_left <= 0:
            return "the token ceiling was reached"
        if self.searches_left <= 0 and self.fetches_left <= 0:
            return "the search and fetch caps were reached"
        return None

    def spend_search(self) -> bool:
        if self.searches_left <= 0 or self.tokens_left <= 0:
            return False
        self.searches += 1
        return True

    def spend_fetch(self) -> bool:
        if self.fetches_left <= 0 or self.tokens_left <= 0:
            return False
        self.fetches += 1
        return True

    def add_tokens(self, n: int) -> None:
        self.tokens += max(0, int(n))

    def allowance(self, searches: int, fetches: int) -> "Allowance":
        """A question's share: its own caps, cut down to what is left. Unused calls stay in the budget for the next question."""
        return Allowance(self, min(searches, self.searches_left), min(fetches, self.fetches_left))

    def summary(self) -> str:
        return (f"{self.searches} of {self.max_searches} searches, {self.fetches} of {self.max_fetches} fetches, "
                f"{self.tokens:,} of {self.max_tokens:,} tokens")


@dataclass
class Allowance:
    """One question's calls. Spending here spends from the run's budget too."""
    budget: Budget
    searches: int
    fetches: int
    used_searches: int = field(default=0)
    used_fetches: int = field(default=0)

    def search(self) -> bool:
        if self.used_searches >= self.searches or not self.budget.spend_search():
            return False
        self.used_searches += 1
        return True

    def fetch(self) -> bool:
        if self.used_fetches >= self.fetches or not self.budget.spend_fetch():
            return False
        self.used_fetches += 1
        return True
