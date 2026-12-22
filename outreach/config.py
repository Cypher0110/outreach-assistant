"""Campaign settings, read from a TOML file."""

import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Campaign:
    sender_name: str
    sender_email: str
    company: str
    postal_address: str
    offer: str
    proof: str
    industries: list[str] = field(default_factory=list)
    countries: list[str] = field(default_factory=list)
    daily_limit: int = 25
    follow_up_days: list[int] = field(default_factory=lambda: [3, 7])

    def __post_init__(self) -> None:
        for name in ("sender_name", "sender_email", "company", "postal_address", "offer"):
            if not str(getattr(self, name)).strip():
                raise ValueError(f"campaign setting '{name}' cannot be empty")
        if self.daily_limit < 1:
            raise ValueError("daily_limit must be at least 1")


def load(path: str | Path) -> Campaign:
    with open(path, "rb") as file:
        return Campaign(**tomllib.load(file))
