from __future__ import annotations

import json
from datetime import datetime
from typing import TYPE_CHECKING, Any

import click

from sentry.runner.decorators import configuration

if TYPE_CHECKING:
    from sentry.users.models.user import User


def _find_user(value: str) -> User:
    """
    Resolve a username or email to exactly one user. Unlike the permission
    commands, this deliberately includes inactive users and users without a
    usable password, since those are precisely the accounts an operator needs
    to inspect and repair.
    """
    from sentry.utils.auth import find_users

    users = find_users(value, with_valid_password=False)
    if not users:
        raise click.ClickException(f"No user matching `{value}`")
    if len(users) > 1:
        raise click.ClickException(
            f"Found more than one user matching `{value}`, use the username instead"
        )
    return users[0]


def _fmt_dt(value: datetime | None) -> str:
    return value.isoformat() if value else "-"


def _user_to_dict(user: User) -> dict[str, Any]:
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "name": user.name,
        "is_active": user.is_active,
        "is_superuser": user.is_superuser,
        "is_staff": user.is_staff,
        "is_managed": user.is_managed,
        "is_unclaimed": user.is_unclaimed,
        "has_usable_password": user.has_usable_password(),
        "date_joined": _fmt_dt(user.date_joined),
        "last_login": _fmt_dt(user.last_login),
        "last_active": _fmt_dt(user.last_active),
    }


def _active_superuser_count(*, excluding: User | None = None) -> int:
    from sentry.users.models.user import User

    queryset = User.objects.filter(is_active=True, is_superuser=True)
    if excluding is not None:
        queryset = queryset.exclude(id=excluding.id)
    return queryset.count()


def _guard_last_superuser(user: User, action: str, force: bool) -> None:
    """
    Refuse to remove the last active superuser; doing so locks everyone out of
    the admin interface and can only be undone from the command line.
    """
    if force or not (user.is_active and user.is_superuser):
        return
    if _active_superuser_count(excluding=user) == 0:
        raise click.ClickException(
            f"`{user.username}` is the last active superuser, refusing to {action}. "
            "Pass --force to do it anyway."
        )


@click.group()
def users() -> None:
    "Manage user accounts."


@users.command(name="list")
@click.option(
    "--status",
    type=click.Choice(["all", "active", "inactive"]),
    default="all",
    show_default=True,
    help="Only show users with this status.",
)
@click.option(
    "--superuser/--no-superuser",
    default=None,
    help="Only show superusers, or only show users that are not superusers.",
)
@click.option(
    "--format",
    "output_format",
    type=click.Choice(["table", "json"]),
    default="table",
    show_default=True,
)
@click.option("--limit", type=click.IntRange(min=1), default=None, help="Maximum users to show.")
@configuration
def list_users(
    status: str, superuser: bool | None, output_format: str, limit: int | None
) -> None:
    "List users."
    from sentry.users.models.user import User

    queryset = User.objects.exclude(is_sentry_app=True).order_by("id")
    if status != "all":
        queryset = queryset.filter(is_active=status == "active")
    if superuser is not None:
        queryset = queryset.filter(is_superuser=superuser)
    if limit is not None:
        queryset = queryset[:limit]

    rows = [_user_to_dict(user) for user in queryset]

    if output_format == "json":
        click.echo(json.dumps(rows, indent=2))
        return

    if not rows:
        click.echo("No users found.")
        return

    header = ("ID", "USERNAME", "ACTIVE", "SUPERUSER", "LAST LOGIN")
    table = [
        (
            str(row["id"]),
            row["username"],
            "yes" if row["is_active"] else "no",
            "yes" if row["is_superuser"] else "no",
            row["last_login"],
        )
        for row in rows
    ]
    widths = [max(len(header[i]), *(len(r[i]) for r in table)) for i in range(len(header))]
    click.echo("  ".join(h.ljust(w) for h, w in zip(header, widths, strict=True)).rstrip())
    for r in table:
        click.echo("  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip())


@users.command()
@click.argument("user")
@click.option("--format", "output_format", type=click.Choice(["text", "json"]), default="text")
@configuration
def show(user: str, output_format: str) -> None:
    "Show details about a user, looked up by username or email."
    user_inst = _find_user(user)
    data = _user_to_dict(user_inst)
    data["has_2fa"] = user_inst.has_2fa()

    if output_format == "json":
        click.echo(json.dumps(data, indent=2))
        return

    for key, value in data.items():
        click.echo(f"{key}: {value}")


@users.command()
@click.argument("user")
@click.option("--force", is_flag=True, help="Allow deactivating the last active superuser.")
@configuration
def deactivate(user: str, force: bool) -> None:
    "Deactivate a user and sign them out of all sessions."
    user_inst = _find_user(user)
    if not user_inst.is_active:
        click.echo(f"`{user_inst.username}` is already inactive")
        return

    _guard_last_superuser(user_inst, "deactivate them", force)

    # Rotating the nonce invalidates every existing session for this user.
    user_inst.refresh_session_nonce()
    user_inst.is_active = False
    user_inst.save(update_fields=["is_active", "session_nonce"])
    click.echo(f"Deactivated `{user_inst.username}`")


@users.command()
@click.argument("user")
@configuration
def activate(user: str) -> None:
    "Re-activate a deactivated user."
    user_inst = _find_user(user)
    if user_inst.is_active:
        click.echo(f"`{user_inst.username}` is already active")
        return

    user_inst.is_active = True
    user_inst.save(update_fields=["is_active"])
    click.echo(f"Activated `{user_inst.username}`")


@users.command(name="set-password")
@click.argument("user")
@click.option(
    "--password",
    default=None,
    help="New password. Prefer the interactive prompt, which keeps it out of shell history.",
)
@configuration
def set_password(user: str, password: str | None) -> None:
    "Set a new password for a user and sign them out of all sessions."
    from django.core.exceptions import ValidationError
    from django.db.models.fields import Field

    from sentry.users.models.user import User

    user_inst = _find_user(user)
    if password is None:
        password = click.prompt("New password", hide_input=True, confirmation_prompt=True)

    field = User._meta.get_field("password")
    assert isinstance(field, Field), field
    try:
        password = field.clean(password, None)
    except ValidationError as e:
        raise click.ClickException("; ".join(e.messages))

    user_inst.set_password(password)
    user_inst.refresh_session_nonce()
    user_inst.save(
        update_fields=["password", "last_password_change", "is_password_expired", "session_nonce"]
    )
    user_inst.clear_lost_passwords()
    click.echo(f"Password updated for `{user_inst.username}`")


@users.command()
@click.argument("user")
@configuration
def promote(user: str) -> None:
    "Make a user a superuser (and staff)."
    user_inst = _find_user(user)
    if not user_inst.is_active:
        raise click.ClickException(f"`{user_inst.username}` is inactive, activate them first")
    if user_inst.is_superuser and user_inst.is_staff:
        click.echo(f"`{user_inst.username}` is already a superuser")
        return

    user_inst.is_superuser = True
    user_inst.is_staff = True
    user_inst.save(update_fields=["is_superuser", "is_staff"])
    click.echo(f"Promoted `{user_inst.username}` to superuser")


@users.command()
@click.argument("user")
@click.option("--force", is_flag=True, help="Allow demoting the last active superuser.")
@configuration
def demote(user: str, force: bool) -> None:
    "Remove superuser and staff status from a user."
    user_inst = _find_user(user)
    if not (user_inst.is_superuser or user_inst.is_staff):
        click.echo(f"`{user_inst.username}` is not a superuser")
        return

    _guard_last_superuser(user_inst, "demote them", force)

    user_inst.is_superuser = False
    user_inst.is_staff = False
    user_inst.save(update_fields=["is_superuser", "is_staff"])
    click.echo(f"Demoted `{user_inst.username}`")
