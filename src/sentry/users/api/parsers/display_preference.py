"""Types and storage keys for the display-preference contract.

`UserOptionsSerializer` stays in `endpoints.user_details`, where it has always
lived and where `users.models.user_option` and getsentry both import it from.
This module holds only what is new: the payload type, the storage-key map, and
the shared write helper, so `UserDetailsEndpoint` and `UserDisplayPreferencesEndpoint`
agree on all three.
"""

from collections.abc import Mapping
from typing import TYPE_CHECKING, Literal, TypedDict

from django.utils.translation import gettext_lazy as _

from sentry.interfaces.stacktrace import StacktraceOrder
from sentry.users.models.user import User
from sentry.utils.dates import get_timezone_choices

if TYPE_CHECKING:
    from django.utils.functional import _StrPromise  # fake type added by django-stubs

TIMEZONE_CHOICES = get_timezone_choices()

# Mirrors `StacktraceOrder`, which is the canonical definition of these values. A
# Literal cannot be derived from an enum, so the members are spelled out and
# STACKTRACE_ORDER_CHOICES below reads its values from the enum itself.
StacktraceOrderValue = Literal["-1", "1", "2"]
Theme = Literal["light", "dark", "system"]
ThemeVariantDark = Literal["default", "ash", "midnight"]
DefaultIssueEvent = Literal["recommended", "latest", "oldest"]
DefaultHomepage = Literal["default", "inbox", "issues"]

# Annotating the choices ties them to the Literal types above: a choice value that is
# not part of the Literal fails type checking. The reverse does not hold, so a Literal
# member with no matching choice passes silently.
STACKTRACE_ORDER_CHOICES: "tuple[tuple[StacktraceOrderValue, _StrPromise], ...]" = (
    (StacktraceOrder.DEFAULT.value, _("Default (let Sentry decide)")),
    (StacktraceOrder.MOST_RECENT_LAST.value, _("Most recent call last")),
    (StacktraceOrder.MOST_RECENT_FIRST.value, _("Most recent call first")),
)
THEME_CHOICES: "tuple[tuple[Theme, _StrPromise], ...]" = (
    ("light", _("Light")),
    ("dark", _("Dark")),
    ("system", _("Default to system")),
)
# Which palette applies in dark mode. `theme` still picks the color scheme.
THEME_VARIANT_DARK_CHOICES: "tuple[tuple[ThemeVariantDark, _StrPromise], ...]" = (
    ("default", _("Default")),
    ("ash", _("Ash")),
    ("midnight", _("Midnight")),
)


def coerce_theme(raw: object) -> Theme:
    """Return the stored color scheme, or "system" if it is unset or not a choice."""
    for value, _label in THEME_CHOICES:
        if raw == value:
            return value
    return "system"


def coerce_theme_variant_dark(raw: object) -> ThemeVariantDark:
    """Return the stored dark palette, or "default" if it is unset or no longer a choice."""
    # A palette can be renamed or retired while rows still hold its old name.
    for value, _label in THEME_VARIANT_DARK_CHOICES:
        if raw == value:
            return value
    return "default"


DEFAULT_ISSUE_EVENT_CHOICES: "tuple[tuple[DefaultIssueEvent, _StrPromise], ...]" = (
    ("recommended", _("Recommended")),
    ("latest", _("Latest")),
    ("oldest", _("Oldest")),
)
DEFAULT_HOMEPAGE_CHOICES: "tuple[tuple[DefaultHomepage, _StrPromise], ...]" = (
    ("default", _("Default")),
    ("inbox", _("Inbox")),
    ("issues", _("Issues")),
)

# Every field name on UserOptionsSerializer. Keeping this as a Literal lets both
# DisplayPreferencesData and DISPLAY_PREFERENCE_OPTION_KEYS below be checked against one another.
DisplayPreferenceField = Literal[
    "language",
    "stacktraceOrder",
    "timezone",
    "clock24Hours",
    "theme",
    "themeVariantDark",
    "defaultIssueEvent",
    "defaultHomepage",
    "prefersIssueDetailsStreamlinedUI",
]


class DisplayPreferencesData(TypedDict, total=False):
    """The validated display-preference payload.

    Mirrors the fields on UserOptionsSerializer. Every field is optional because
    the serializer is always used with partial=True.
    """

    language: str
    stacktraceOrder: StacktraceOrderValue
    timezone: str
    clock24Hours: bool
    theme: Theme
    themeVariantDark: ThemeVariantDark
    defaultIssueEvent: DefaultIssueEvent
    defaultHomepage: DefaultHomepage
    prefersIssueDetailsStreamlinedUI: bool


# Maps each API field to the key the value is stored under in UserOption. An entry whose
# key is not a DisplayPreferencesData field fails type checking. An entry that is *missing* does
# not: DRF declares serializer fields at runtime, so type checking cannot see them. A
# field added to the serializer but not to this map validates and is then never written.
DISPLAY_PREFERENCE_OPTION_KEYS: Mapping[DisplayPreferenceField, str] = {
    "theme": "theme",
    "themeVariantDark": "theme_variant_dark",
    "language": "language",
    "timezone": "timezone",
    "stacktraceOrder": "stacktrace_order",
    "defaultIssueEvent": "default_issue_event",
    "defaultHomepage": "default_homepage",
    "clock24Hours": "clock_24_hours",
    "prefersIssueDetailsStreamlinedUI": "prefers_issue_details_streamlined_ui",
}


def write_display_preferences(user: User, options: DisplayPreferencesData) -> None:
    """Persist the supplied display preferences. Fields absent from `options` are left alone."""
    # Imported lazily: UserOption.write_relocation_import imports UserOptionsSerializer
    # from here, so a module-level import would close the cycle.
    from sentry.users.models.user_option import UserOption

    for api_field, option_key in DISPLAY_PREFERENCE_OPTION_KEYS.items():
        if api_field in options:
            UserOption.objects.set_value(user=user, key=option_key, value=options[api_field])
