let lastEventId: string | undefined;

export function getLastEventId(): string | undefined {
  return lastEventId;
}

export function setLastEventId(eventId: string | undefined) {
  lastEventId = eventId;
}
