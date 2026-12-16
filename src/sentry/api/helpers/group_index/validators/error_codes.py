"""
Machine-readable `code`s for the 400s an issue update returns when it can't
resolve issues as asked. The response carries the code next to the usual
messages, so clients such as the Sentry CLI can tell the failures apart
without matching on message text.
"""

RELEASE_NOT_FOUND = "release_not_found"
"""`inRelease` names a version the project has no release for."""

NO_RELEASES = "no_releases"
"""`inNextRelease`, or `inRelease: latest`, on a project with no releases."""

REPOSITORY_NOT_FOUND = "repository_not_found"
"""`inCommit.repository` names no repository in the organization."""

COMMIT_NOT_FOUND = "commit_not_found"
"""`inCommit.commit` isn't a commit Sentry has for that repository."""

NOT_MANUALLY_RESOLVABLE = "issue_not_manually_resolvable"
"""One of the issues has a type that only resolves on its own."""

NOT_MANUALLY_UNRESOLVABLE = "issue_not_manually_unresolvable"
"""One of the issues is resolved and has a type that only reopens on its own."""

STATUS_DETAILS_ERROR_CODES = frozenset(
    {RELEASE_NOT_FOUND, NO_RELEASES, REPOSITORY_NOT_FOUND, COMMIT_NOT_FOUND}
)
"""Codes that `statusDetails` validation raises."""
