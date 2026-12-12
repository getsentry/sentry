import pytest

from sentry.replays.post_process import _archived_row, extract_click_fields
from sentry.replays.validators import VALID_FIELD_SET


def test_archived_row_contains_all_of_valid_field_set() -> None:
    ret = _archived_row("replay_id", 123)
    missing_keys = frozenset(VALID_FIELD_SET) - ret.keys()
    assert not missing_keys


SEGMENT_ROW = {"click_tag": "", "click_classes": [], "click_alt": ""}
DIV_CLICK_ROW = {"click_tag": "div", "click_classes": ["class1", "class2"], "click_alt": "Alt"}
BUTTON_CLICK_ROW = {"click_tag": "button", "click_classes": ["class1", "class3"], "click_alt": ""}


@pytest.mark.parametrize(
    "rows",
    [
        [SEGMENT_ROW, DIV_CLICK_ROW, BUTTON_CLICK_ROW],
        [BUTTON_CLICK_ROW, SEGMENT_ROW, DIV_CLICK_ROW],
    ],
)
def test_extract_click_fields_keeps_each_click_together(rows: list[dict[str, object]]) -> None:
    item = {column: [row[column] for row in rows] for column in SEGMENT_ROW}

    clicks = sorted(extract_click_fields(item), key=lambda click: click["click.tag"] or "")

    empty_click = {
        "click.alt": None,
        "click.label": None,
        "click.classes": None,
        "click.component_name": None,
        "click.id": None,
        "click.role": None,
        "click.tag": None,
        "click.testid": None,
        "click.text": None,
        "click.title": None,
    }
    assert clicks == [
        {**empty_click, "click.tag": "button", "click.classes": ["class1", "class3"]},
        {
            **empty_click,
            "click.tag": "div",
            "click.classes": ["class1", "class2"],
            "click.alt": "Alt",
        },
    ]
    assert item == {}
