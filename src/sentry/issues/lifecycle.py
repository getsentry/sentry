from enum import Enum, auto
from typing import TypedDict


class IssueStateChange(Enum):
    ESCALATING = auto()
    ONGOING = auto()


class SnoozeDetails(TypedDict):
    until: str | None
    count: int | None
    window: int | None
    user_count: int | None
    user_window: int | None
