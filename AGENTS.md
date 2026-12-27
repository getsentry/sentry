# Sentry

Read the guide for the area you're changing. Each has its own commands.

- Backend (`src/`): `src/AGENTS.md`
- Python tests (`tests/`): `tests/AGENTS.md`
- Frontend (`static/`): `static/AGENTS.md`
- GitHub Actions (`.github/workflows/`): `docs/github-actions.md`
- Adding or removing options and feature flags: `docs/options.md`
- Dev environment and server: **`setup-dev`** skill

## Always

- This repo is public. Never put customer information (org slugs, user emails, account names, customer IDs, support ticket details) in code, comments, tests, fixtures, commits, or PRs. Use synthetic values such as `org-slug` and `user@example.com`.
- Frontend (`static/`) and backend (`src/`, `tests/`) deploy separately. Put them in separate PRs, and land the backend first when the frontend depends on it.
