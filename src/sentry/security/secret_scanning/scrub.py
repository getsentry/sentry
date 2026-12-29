from sentry_sdk.types import Event, Hint


def scrub_tokens_from_event(event: Event, hint: Hint) -> Event:
    """
    Drop the request body and stack-frame locals from an outgoing SDK event.
    Both can hold plaintext tokens submitted to a secret-scanning endpoint.
    """
    request = event.get("request")
    if request is not None:
        request.pop("data", None)
    for interface in (event.get("exception"), event.get("threads")):
        for value in (interface or {}).get("values") or []:
            for frame in (value.get("stacktrace") or {}).get("frames") or []:
                frame.pop("vars", None)
    return event
