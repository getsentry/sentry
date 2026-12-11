import pytest
from django.template import engines
from django.test import RequestFactory, override_settings


@pytest.mark.parametrize(
    "input, output",
    (
        # Basic nothing fancy
        ('{% script %}alert("hi"){% endscript %}', '<script nonce="r@nD0m">alert("hi")</script>'),
        # Basic with attributes
        (
            '{% script async=True defer=True type="text/javascript" %}alert("hi"){% endscript %}',
            '<script async defer nonce="r@nD0m" type="text/javascript">alert("hi")</script>',
        ),
        # Wrap script tag used for highlighting
        (
            """
        {% script async=True defer=True type="text/javascript" %}
        <script>alert("hi")</script>
        {% endscript %}""",
            '<script async defer nonce="r@nD0m" type="text/javascript">alert("hi")</script>',
        ),
        # Content with newlines and whitespace.
        (
            """
        {% script %}
        <script>
        alert("hi")
        </script>
        {% endscript %}""",
            '<script nonce="r@nD0m">alert("hi")</script>',
        ),
        # Match closing script tags case-insensitively, as browsers do.
        (
            '{% script %}<script>alert("hi")</SCRIPT>{% endscript %}',
            '<script nonce="r@nD0m">alert("hi")</script>',
        ),
        # Match whitespace and attributes in closing script tags.
        (
            '{% script %}<script>alert("hi")</script\t\n bar>{% endscript %}',
            '<script nonce="r@nD0m">alert("hi")</script>',
        ),
        # src with static string
        (
            '{% script src="/app.js" %}{% endscript %}',
            '<script nonce="r@nD0m" src="/app.js"></script>',
        ),
        # src with variable string name
        (
            "{% script src=url_path %}{% endscript %}",
            '<script nonce="r@nD0m" src="/asset.js"></script>',
        ),
        # src with variable string name
        (
            "{% script src=url_path|upper %}{% endscript %}",
            '<script nonce="r@nD0m" src="/ASSET.JS"></script>',
        ),
    ),
)
def test_script_context(input: str, output: str) -> None:
    request = RequestFactory().get("/")
    request.csp_nonce = "r@nD0m"

    prefix = "{% load sentry_assets %}"
    result = (
        engines["django"]
        .from_string(prefix + input)
        .render(context={"request": request, "url_path": "/asset.js"})
        .strip()
    )
    assert result == output


def test_absolute_stable_image_url() -> None:
    template = engines["django"].from_string(
        "{% load sentry_assets %}{% absolute_stable_image_url 'sentry' 'images/email/logo.png' %}"
    )
    with override_settings(STATIC_STABLE_IMAGES_URL="https://static.example.com/_stable/"):
        result = template.render()
    assert result == "https://static.example.com/_stable/sentry/images/email/logo.png"
