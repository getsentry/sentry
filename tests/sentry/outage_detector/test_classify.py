from dataclasses import replace

import pytest

from sentry.outage_detector.classify import (
    ClassifiedCall,
    SkipReason,
    SpanCall,
    classify_span,
    host_from_url,
)
from sentry.outage_detector.client_classes import BACKEND, BROWSER, MOBILE
from sentry.outage_detector.outcomes import Outcome


@pytest.mark.parametrize(
    "url,host",
    [
        ("https://api.stripe.com/v1/charges", "api.stripe.com"),
        ("https://API.Stripe.com:443/v1?x=1", "api.stripe.com"),
        ("https://user:pass@api.stripe.com/v1", "api.stripe.com"),
        ("https://api.stripe.com?x=https://other.com/", "api.stripe.com"),
        ("https://api.stripe.com#frag", "api.stripe.com"),
        ("https://api.stripe.com./v1", "api.stripe.com"),
        ("api.stripe.com/v1/charges", "api.stripe.com"),
        ("api.stripe.com:443/v1/charges", "api.stripe.com"),
        ("https://[::1/v1", None),
        ("/v1/charges", None),
        ("/checkout?next=https://api.stripe.com/v1", None),
        ("api.example.com/redirect?u=http://api.stripe.com/", "api.example.com"),
        ("#https://api.stripe.com", None),
        ("", None),
        ("https://", None),
    ],
)
def test_host_from_url(url: str, host: str | None) -> None:
    assert host_from_url(url) == host


_STRIPE_OK = SpanCall(
    url="https://api.stripe.com/v1/charges",
    status_code=200,
    sdk_name="sentry.python.django",
    platform="python",
    origin=None,
    client_sample_rate=None,
    server_sample_rate=None,
)


@pytest.mark.parametrize(
    "call,expected",
    [
        (_STRIPE_OK, ClassifiedCall("stripe", BACKEND, Outcome.OK, 1)),
        (
            replace(_STRIPE_OK, status_code=503),
            ClassifiedCall("stripe", BACKEND, Outcome.SERVER_ERROR, 1),
        ),
        (
            replace(_STRIPE_OK, status_code=429),
            ClassifiedCall("stripe", BACKEND, Outcome.CLIENT_ERROR, 1),
        ),
        (
            replace(_STRIPE_OK, status_code=None),
            ClassifiedCall("stripe", BACKEND, Outcome.NO_RESPONSE, 1),
        ),
        (
            replace(_STRIPE_OK, client_sample_rate=0.1, server_sample_rate=0.5),
            ClassifiedCall("stripe", BACKEND, Outcome.OK, 20),
        ),
        (
            replace(_STRIPE_OK, sdk_name="sentry.cocoa"),
            ClassifiedCall("stripe", MOBILE, Outcome.OK, 1),
        ),
        (
            replace(_STRIPE_OK, sdk_name="sentry.java.android", platform="java"),
            ClassifiedCall("stripe", MOBILE, Outcome.OK, 1),
        ),
        (
            replace(_STRIPE_OK, sdk_name="sentry.javascript.react", platform=None),
            ClassifiedCall("stripe", BROWSER, Outcome.OK, 1),
        ),
        (replace(_STRIPE_OK, sdk_name=None), ClassifiedCall("stripe", BACKEND, Outcome.OK, 1)),
        (
            replace(_STRIPE_OK, sdk_name=None, platform="javascript"),
            ClassifiedCall("stripe", BROWSER, Outcome.OK, 1),
        ),
        (
            replace(_STRIPE_OK, url="https://sqs.us-east-1.amazonaws.com/"),
            ClassifiedCall("aws/sqs/us-east-1", BACKEND, Outcome.OK, 1),
        ),
        (replace(_STRIPE_OK, url=None), SkipReason.NO_URL),
        (replace(_STRIPE_OK, url="/v1/charges"), SkipReason.NOT_LISTED),
        (replace(_STRIPE_OK, url="https://example.com/"), SkipReason.NOT_LISTED),
        (replace(_STRIPE_OK, sdk_name=None, platform=None), SkipReason.NO_SDK_OR_PLATFORM),
        (
            replace(_STRIPE_OK, sdk_name="sentry.javascript.nextjs", platform=None),
            ClassifiedCall("stripe", BACKEND, Outcome.OK, 1),
        ),
        (
            replace(
                _STRIPE_OK,
                sdk_name="sentry.javascript.nextjs",
                platform=None,
                origin="auto.http.browser",
            ),
            ClassifiedCall("stripe", BROWSER, Outcome.OK, 1),
        ),
        (
            replace(_STRIPE_OK, sdk_name="sentry.javascript.unreal", platform=None),
            SkipReason.UNLISTED_SDK_NO_PLATFORM,
        ),
        (replace(_STRIPE_OK, sdk_name="made.up", platform="made-up"), SkipReason.UNLISTED_PLATFORM),
        (
            replace(_STRIPE_OK, url="https://" + "a." * 200 + "api.stripe.com/"),
            SkipReason.NOT_LISTED,
        ),
        (
            replace(_STRIPE_OK, sdk_name="sentry.cocoa" + "." * 200, platform="python"),
            ClassifiedCall("stripe", BACKEND, Outcome.OK, 1),
        ),
    ],
)
def test_classify_span(call: SpanCall, expected: ClassifiedCall | SkipReason) -> None:
    assert classify_span(call) == expected
