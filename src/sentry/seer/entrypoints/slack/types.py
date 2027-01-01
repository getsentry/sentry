from typing import TypedDict


class SlackThreadDetails(TypedDict):
    thread_ts: str
    channel_id: str


class SlackMessage(TypedDict):
    ts: str
    user: str
    text: str
