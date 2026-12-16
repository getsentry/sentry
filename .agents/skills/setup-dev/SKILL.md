---
name: setup-dev
description: Set up and manage the Sentry development environment with mise (`mise run setup`; devenv is optional). Handles fresh setup, updating existing environments, starting dev services, resetting the database, per-worktree environment setup (each worktree needs its own `mise run setup`/.venv), and troubleshooting. Use when asked to "set up sentry", "setup dev environment", "get sentry running", "start dev server", "devenv setup", "devservices not working", "sentry won't start", "reset the database", "new worktree venv/devenv setup", or any development environment issue.
---

# Set Up Sentry Development Environment

Walk the user through getting Sentry running locally. The full process from a bare machine takes **30-45 minutes** — most of that is downloading dependencies and Docker images. Set expectations clearly at each step.

**AL MCP**: If the `al` MCP server is available, use `al_search_docs` and `al_read_doc` for detailed troubleshooting. The AL docs cover devenv, devservices, and common issues in depth. The AL server is part of the [devinfra-mcp](https://github.com/getsentry/devinfra-mcp) project — see that repo for setup instructions if the server isn't configured yet. The SSE endpoint is configured in `.pi/mcp.json` (pi) or `.mcp.json` (Claude Code).

## Step 1: Detect Current State

Before doing anything, assess what's already installed. Run all of these:

```bash
# Check OS
uname -s && uname -m

# Check shell
echo $SHELL

# Check mise
mise --version 2>/dev/null

# Check devenv (optional)
which devenv 2>/dev/null || ls ~/.local/share/sentry-devenv/bin/devenv 2>/dev/null

# Check Docker runtime
docker context ls 2>/dev/null
docker info --format '{{.Name}}' 2>/dev/null

# Check OrbStack
which orbctl 2>/dev/null && orbctl status 2>/dev/null

# Check Colima
which colima 2>/dev/null && colima status 2>/dev/null

# Check if repo is already set up
ls .venv/bin/sentry 2>/dev/null && ls node_modules/.bin 2>/dev/null
```

Based on results, skip to the appropriate step. If everything is installed, jump to Step 6.

## Step 2: Install Prerequisites (macOS)

### Xcode Command Line Tools

```bash
xcode-select -p 2>/dev/null || xcode-select --install
```

If not installed, the user must complete the interactive install dialog (~10 min). Wait for it.

### Homebrew

```bash
which brew || /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

### Docker Runtime — OrbStack or Colima

Ask the user which they prefer. Explain the tradeoffs:

| Runtime      | Pros                                                   | Cons                                                     |
| ------------ | ------------------------------------------------------ | -------------------------------------------------------- |
| **Colima**   | Official Sentry recommendation, all scripts support it | Can have DNS issues on WiFi changes                      |
| **OrbStack** | Faster, lower resource usage, better UI                | Some Sentry scripts assume Colima — may need workarounds |

**If choosing OrbStack:**

```bash
brew install --cask orbstack
```

Then start OrbStack from Applications. Verify: `docker info`

**If choosing Colima:**
getsentry/setup installs colima as a global mise tool, and `mise run setup` starts it — no separate step needed.

**Important**: Do NOT run Docker Desktop alongside either runtime — it causes conflicts.

## Step 3: Install mise

`mise run setup` sets up the checkout. devenv is optional: `devenv sync` runs the same task.

```bash
mise --version 2>/dev/null
```

If mise is missing on a Sentry laptop, run getsentry/setup. It installs mise at `~/.local/bin/mise`, puts `~/.local/bin` and mise's shims on `PATH` in `~/.zprofile`, and installs colima, lima, the docker CLI, and `gh` as global mise tools. External contributors install mise from https://mise.jdx.dev and put `~/.local/share/mise/shims` on `PATH`.

An existing devenv install keeps working. Its shell config puts `~/.local/share/sentry-devenv/bin` on `PATH`, and `devenv sync` installs mise if it is missing, then runs `mise install` and `mise run setup`.

**Tell the user to restart their terminal** after a `PATH` change.

## Step 4: Trust the Repository (First Time Only)

```bash
mise trust
```

mise reads `mise.toml` only from trusted directories.

## Step 5: Set Up the Environment

This is the longest step. Tell the user:

> **This will take 10-20 minutes** on first run. It installs Python, Node, all pip/npm dependencies, and runs database migrations. Later runs are much faster (2-5 min).

```bash
mise run setup
```

Or, with devenv installed:

```bash
devenv sync
```

No shell activation is needed afterward. `mise run serve` starts the dev server with the environment from `mise.toml`. Other commands that need that environment run through `mise exec --`; Node tools also run through mise's shims.

### If setup fails

Common causes:

1. **Docker not running** — start OrbStack or Colima first
2. **colima or docker not on `PATH`** — run getsentry/setup
3. **Network issues** — retry; some downloads are large

Run `mise doctor` for mise problems. With devenv, `devenv doctor` also checks its own install.

## Step 6: Start Services

### First: Start Docker Images

```bash
mise exec -- uv run devservices up
```

**⏱️ First run: 5-10 minutes.** It pulls many Docker images (PostgreSQL, Redis, Kafka, ClickHouse, Snuba, Relay, etc.). This is a one-time cost. Tell the user:

> This is downloading all the Docker images Sentry needs. It looks like a lot — that's normal. Subsequent starts take ~30 seconds.

**Subsequent runs: ~30 seconds.**

### OrbStack Socket Issue

If `devservices up` or `devservices serve` fails with:

```
Make sure colima is running. Run `devenv colima start`.
```

...but the user is using OrbStack, the `devservices.py` command is checking for the Colima socket only. Check `src/sentry/runner/commands/devservices.py`:

```bash
grep -n "colima\|docker.sock\|orbstack" src/sentry/runner/commands/devservices.py
```

The `_find_docker_socket()` function needs to check multiple socket paths. On macOS it should try, in order:

1. `~/.colima/default/docker.sock` (Colima)
2. `~/.orbstack/run/docker.sock` (OrbStack)
3. `/var/run/docker.sock` (Docker Desktop / default)

If only Colima is checked, patch it to support all runtimes. Read `references/orbstack-fix.md` for the exact pattern.

### Then: Seed the Database

If this is a first-time setup, the database needs seeding:

```bash
.venv/bin/sentry upgrade --noinput
```

This runs all Django migrations AND creates default data (organizations, roles, projects, and the admin@sentry.io / admin superuser). Without this, the dev server will 500 on every page.

**Do NOT just run `sentry django migrate`** — that only runs migrations without seeding the required default data.

## Step 7: Start the Dev Server

```bash
mise run serve
```

Or directly:

```bash
.venv/bin/sentry devserver
```

### What to Expect on Startup

**Kafka topic warnings are normal.** On first start, you'll see many lines like:

```
[WARNING] sentry.batching-kafka-consumer: Topic 'taskworker' or its partitions are not ready, retrying...
```

These settle down after 30-60 seconds as Kafka auto-creates topics. Don't panic.

### Access the Dev Server

- **URL**: http://dev.sentry.localhost:8000
- **Login**: admin@sentry.io / admin

### Required: Sentry Cookie Sync Extension

**Without this extension, the UI shows a blank white screen.** Install it:

https://chromewebstore.google.com/detail/sentry-cookie-sync/kchlmkcdfohlmobgojmipoppgpedhijh

This syncs auth cookies between sentry.io and dev.sentry.localhost. It's not optional.

## Day-to-Day Commands

After initial setup, the daily workflow is:

```bash
cd ~/Projects/sentry    # (or wherever the repo lives)
mise exec -- uv run devservices up           # start background services (~30s)
mise run serve                               # start dev server
# → http://dev.sentry.localhost:8000
```

After pulling new code:

```bash
mise run setup           # update dependencies + migrations (2-5 min)
```

### Reset the database

```bash
make reset-db
```

### Git worktrees

Each worktree has its own `.venv`. When you create a worktree with `git worktree add`, a post-checkout hook runs `mise run setup` (or `devenv sync`) in it to set up the dev environment. Otherwise run `mise run setup` once in the new worktree.

## Troubleshooting Decision Tree

| Symptom                                         | Likely Cause                              | Fix                                                     |
| ----------------------------------------------- | ----------------------------------------- | ------------------------------------------------------- |
| `devenv sync` fails with version error          | Outdated devenv                           | `mise run setup`, or `devenv update`                    |
| `devservices up` says "colima not running"      | Using OrbStack, script only checks Colima | Patch `devservices.py` — see Step 6                     |
| Server 500s on every page                       | DB not seeded                             | `.venv/bin/sentry upgrade --noinput`                    |
| `relation "sentry_organization" does not exist` | Migrations not run                        | `.venv/bin/sentry upgrade --noinput`                    |
| White/blank screen in browser                   | Cookie Sync extension missing             | Install the Chrome extension                            |
| Kafka topic warnings on startup                 | Normal first-boot behavior                | Wait 30-60 seconds                                      |
| Port already in use                             | Stale containers                          | `docker rm -f $(docker ps -aq)` then retry              |
| Everything is broken                            | Nuclear option                            | `devservices purge && mise run setup && devservices up` |
| DNS failures in Docker                          | Colima DNS stale                          | `colima restart`                                        |

For deeper troubleshooting, use the AL MCP if available ([devinfra-mcp](https://github.com/getsentry/devinfra-mcp)):

```
al_search_docs(query="<symptom keywords>")
al_read_doc(path="devenv/troubleshooting.md", query="<specific issue>")
```
