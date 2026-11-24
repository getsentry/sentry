from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from sentry.agent_signup.service import (
    expire_claim_code,
    expire_registrations,
    ip_bucket_hash,
)
from sentry.models.agentregistration import AgentRegistration
from sentry.ratelimits import backend as ratelimiter


class Command(BaseCommand):
    help = "POC: manage anonymous agent signup registrations"

    def add_arguments(self, parser: CommandParser) -> None:
        sub = parser.add_subparsers(dest="action", required=True)
        expire = sub.add_parser("expire", help="Expire unclaimed registrations past expires_at")
        expire.add_argument(
            "--force", nargs="*", default=None, help="Expire these registration ids now"
        )
        code = sub.add_parser("expire-claim-code", help="Test hook: expire a live claim code")
        code.add_argument("registration_id")
        reset = sub.add_parser("reset-ratelimits", help="Test hook: reset registration limits")
        reset.add_argument("--ip", action="append", default=["127.0.0.1"])

    def handle(self, *args: Any, **options: Any) -> None:
        action = options["action"]
        if action == "expire":
            count = expire_registrations(force_ids=options["force"] or None)
            self.stdout.write(f"expired {count} registration(s)\n")
        elif action == "expire-claim-code":
            expire_claim_code(options["registration_id"])
            self.stdout.write("expired claim code\n")
        elif action == "reset-ratelimits":
            buckets = {ip_bucket_hash(ip) for ip in options["ip"]}
            buckets.update(AgentRegistration.objects.values_list("ip_bucket", flat=True))
            for bucket in buckets:
                ratelimiter.reset(f"agent-signup:identity:ip:{bucket}", window=3600)
            ratelimiter.reset("agent-signup:identity:global", window=3600)
            for ip in options["ip"]:
                ratelimiter.reset(f"oauth:device_verify:{ip}", window=60)
            self.stdout.write("reset\n")
