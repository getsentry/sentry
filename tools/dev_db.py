"""Create, drop, migrate, and reset the local development databases."""

from __future__ import annotations

import argparse
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Sequence

POSTGRES_CONTAINER = "postgres-postgres-1"
DATABASES = ("sentry", "control", "region", "secondary")
LOCKFILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "migrations_lockfile.txt"
)
LOCKFILE_HEAD = re.compile(r"^(\w+): (\w+)$")


def _pg(*cmd: str) -> list[str]:
    return ["docker", "exec", POSTGRES_CONTAINER, *cmd, "-h", "127.0.0.1", "-U", "postgres"]


def _sentry(*args: str) -> None:
    # sys.executable keeps every step on the interpreter that runs this module.
    subprocess.run((sys.executable, "-m", "sentry", *args), check=True)


def create() -> None:
    for name in DATABASES:
        print(f"--> Creating '{name}' database", flush=True)
        proc = subprocess.run(
            (*_pg("createdb"), "-E", "utf-8", name), capture_output=True, text=True
        )
        if proc.returncode != 0 and f'database "{name}" already exists' not in proc.stderr:
            sys.stderr.write(proc.stderr)
            raise subprocess.CalledProcessError(proc.returncode, proc.args)


def drop() -> None:
    for name in DATABASES:
        print(f"--> Dropping '{name}' database", flush=True)
        subprocess.run((*_pg("dropdb"), "--if-exists", name), check=True)


def migrate() -> None:
    create()
    print("--> Applying migrations", flush=True)
    _sentry("upgrade", "--noinput")


def reset() -> None:
    drop()
    migrate()
    if "GITHUB_ACTIONS" in os.environ:
        print("--> Creating a superuser account", flush=True)
        _sentry(
            "createuser", "--superuser", "--email", "foo@tbd.com", "--no-password", "--no-input"
        )
    else:
        print("Log in as admin@sentry.io with password admin.")
    print("Finished resetting database. To load mock data, run `./bin/load-mocks`")


def migrated_databases() -> tuple[str, ...]:
    """The databases `sentry upgrade` migrates, per SILO_DEVSERVER in sentry/conf/server.py."""
    if os.environ.get("SENTRY_SILO_DEVSERVER"):
        return ("region", "control")
    return ("sentry",)


def migrations_applied(databases: tuple[str, ...], lockfiles: tuple[str, ...]) -> bool:
    """Whether each database has every app's latest migration from the lockfiles."""
    heads: list[tuple[str, ...]] = []
    for lockfile in lockfiles:
        with open(lockfile) as f:
            heads += [m.groups() for m in map(LOCKFILE_HEAD.match, f.read().splitlines()) if m]
    if not heads:
        return False
    # LOCKFILE_HEAD only matches word characters, so the names are safe to inline.
    values = ", ".join(f"('{app}', '{name}')" for app, name in heads)
    query = f"select count(*) from django_migrations where (app, name) in ({values})"
    for database in databases:
        try:
            p = subprocess.run(
                (*_pg("psql"), "-d", database, "-tAc", query),
                capture_output=True,
                text=True,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        if p.returncode != 0 or p.stdout.strip() != str(len(heads)):
            return False
    return True


COMMANDS = {"create": create, "drop": drop, "migrate": migrate, "reset": reset}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=(*COMMANDS, "migrated"))
    args = parser.parse_args(argv)
    if args.command == "migrated":
        return 0 if migrations_applied(migrated_databases(), (LOCKFILE,)) else 1
    try:
        COMMANDS[args.command]()
    except subprocess.CalledProcessError as e:
        print(f"--> Failed: {shlex.join(e.cmd)}", file=sys.stderr)
        return e.returncode or 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
