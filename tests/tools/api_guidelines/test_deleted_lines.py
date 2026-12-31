from __future__ import annotations

from tools.api_guidelines.deleted_lines import (
    DeletedLine,
    DeletedLineMatch,
    match_deleted_line,
    parse_deleted_lines,
)

TEAM = "src/sentry/api/serializers/models/team.py"

# `git diff --unified=0` for a PR that deletes one line of team.py, renames a file while
# deleting a line of it, deletes a whole file, and adds a line without deleting any
DIFF = """\
diff --git a/src/sentry/api/serializers/models/team.py b/src/sentry/api/serializers/models/team.py
index 1111111..2222222 100644
--- a/src/sentry/api/serializers/models/team.py
+++ b/src/sentry/api/serializers/models/team.py
@@ -42 +41,0 @@ class TeamSerializerResponse(TypedDict):
-    teamRole: str | None
@@ -90,2 +89,2 @@ def serialize(self, obj, attrs, user):
-            "teamRole": attrs["role"],
---          old comment that starts with dashes
+            "role": attrs["role"],
+            "slug": obj.slug,
diff --git a/src/sentry/old_name.py b/src/sentry/new_name.py
similarity index 90%
rename from src/sentry/old_name.py
rename to src/sentry/new_name.py
index 3333333..4444444 100644
--- a/src/sentry/old_name.py
+++ b/src/sentry/new_name.py
@@ -7 +7 @@ def helper():
-    return "dateCreated"
+    return "created"
diff --git a/src/sentry/gone.py b/src/sentry/gone.py
deleted file mode 100644
index 5555555..0000000
--- a/src/sentry/gone.py
+++ /dev/null
@@ -1 +0,0 @@
-GONE = "isGone"
diff --git a/src/sentry/added.py b/src/sentry/added.py
index 6666666..7777777 100644
--- a/src/sentry/added.py
+++ b/src/sentry/added.py
@@ -3,0 +4 @@ def added():
+    return "teamRole"
"""


def test_parse_deleted_lines() -> None:
    assert parse_deleted_lines(DIFF) == [
        DeletedLine(path=TEAM, line=42, text="    teamRole: str | None"),
        DeletedLine(path=TEAM, line=90, text='            "teamRole": attrs["role"],'),
        DeletedLine(path=TEAM, line=91, text="--          old comment that starts with dashes"),
        DeletedLine(path="src/sentry/new_name.py", line=7, text='    return "dateCreated"'),
        DeletedLine(path="src/sentry/gone.py", line=1, text='GONE = "isGone"'),
    ]


def test_a_quoted_name_matches() -> None:
    deleted = [DeletedLine(path=TEAM, line=90, text='            "teamRole": attrs["role"],')]

    assert match_deleted_line("teamRole", deleted) == DeletedLineMatch(
        path=TEAM, line=90, field="teamRole"
    )


def test_a_name_inside_a_longer_one_is_not_a_match() -> None:
    deleted = [
        DeletedLine(path=TEAM, line=42, text="    teamRole: str | None"),
        DeletedLine(path=TEAM, line=43, text="    role_name: str"),
        DeletedLine(path=TEAM, line=44, text="    role: str"),
    ]

    assert match_deleted_line("role", deleted) == DeletedLineMatch(path=TEAM, line=44, field="role")


def test_lines_in_one_file_match_the_first() -> None:
    deleted = [
        DeletedLine(path=TEAM, line=42, text="    teamRole: str | None"),
        DeletedLine(path=TEAM, line=90, text='            "teamRole": attrs["role"],'),
    ]

    assert match_deleted_line("teamRole", deleted) == DeletedLineMatch(
        path=TEAM, line=42, field="teamRole"
    )


def test_lines_in_different_files_match_none() -> None:
    deleted = [
        DeletedLine(path=TEAM, line=42, text="    teamRole: str | None"),
        DeletedLine(
            path="src/sentry/api/serializers/models/member.py", line=7, text="    teamRole: str"
        ),
    ]

    assert match_deleted_line("teamRole", deleted) is None


def test_no_line_naming_the_field_matches_none() -> None:
    deleted = [DeletedLine(path=TEAM, line=50, text="    slug: str")]

    assert match_deleted_line("teamRole", deleted) is None
