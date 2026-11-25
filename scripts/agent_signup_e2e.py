#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["requests", "sentry-sdk"]
# ///
"""
End-to-end check of the anonymous agent signup POC (auth.md "user claimed" flow).

Acts as a fresh agent against a devserver over plain HTTP, and as a human claimer
through the same HTTP API the device approval page uses. Admin steps (creating the
human users, resetting limits, forcing expiry) run on the box through `box exec`.

    box forward agent-signup 8000
    uv run scripts/agent_signup_e2e.py --base http://localhost:8000 --box agent-signup
"""

from __future__ import annotations

import argparse
import hashlib
import secrets
import shlex
import subprocess
import sys
import time
import traceback
from dataclasses import dataclass, field
from typing import Any

import requests

CLAIM_GRANT = "urn:workos:agent-auth:grant-type:claim"
JWT_BEARER = "urn:ietf:params:oauth:grant-type:jwt-bearer"
RESULTS: list[tuple[str, bool, str]] = []


def out(line: str) -> None:
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def check(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((name, ok, detail))
    out(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" ({detail})" if detail and not ok else ""))
    return ok


@dataclass
class Ctx:
    base: str
    box: str
    run_id: str = field(default_factory=lambda: secrets.token_hex(3))

    def url(self, path: str) -> str:
        return f"{self.base}{path}"

    def admin(self, command: str) -> str:
        script = f"cd /workspace/getsentry && {command}"
        out = subprocess.run(
            ["box", "exec", self.box, script], capture_output=True, text=True, timeout=300
        )
        if out.returncode != 0:
            raise RuntimeError(f"box exec failed: {command}\n{out.stdout}\n{out.stderr}")
        return out.stdout


# ---------------------------------------------------------------------------
# Agent side
# ---------------------------------------------------------------------------


def solve(challenge: dict[str, Any]) -> dict[str, Any]:
    h = hashlib.sha256(challenge["challenge"].encode()).digest()
    step = challenge["iterations"] // challenge["segments"]
    checkpoints = []
    for _ in range(challenge["segments"]):
        for _ in range(step):
            h = hashlib.sha256(h).digest()
        checkpoints.append(h.hex())
    return {"challenge": challenge["challenge"], "checkpoints": checkpoints}


def get_pow(ctx: Ctx) -> dict[str, Any]:
    r = requests.post(ctx.url("/api/0/agent/challenge/"), timeout=30)
    r.raise_for_status()
    started = time.monotonic()
    solution = solve(r.json())
    out(f"       solved PoW in {time.monotonic() - started:.1f}s")
    return solution


def register(ctx: Ctx, pow_solution: Any) -> requests.Response:
    body: dict[str, Any] = {"type": "anonymous"}
    if pow_solution is not None:
        body["pow"] = pow_solution
    return requests.post(ctx.url("/agent/identity"), json=body, timeout=60)


def exchange(ctx: Ctx, assertion: str) -> requests.Response:
    return requests.post(
        ctx.url("/oauth/token/"),
        data={"grant_type": JWT_BEARER, "assertion": assertion},
        timeout=30,
    )


def access_token(ctx: Ctx, reg: dict[str, Any]) -> str:
    r = exchange(ctx, reg["identity_assertion"])
    r.raise_for_status()
    return r.json()["access_token"]


def sandbox_status(ctx: Ctx, token: str) -> requests.Response:
    return requests.get(ctx.url("/api/0/agent/sandbox/"), headers=bearer(token), timeout=30)


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def poll_claim(ctx: Ctx, claim_token: str) -> requests.Response:
    return requests.post(
        ctx.url("/oauth/token/"),
        data={"grant_type": CLAIM_GRANT, "claim_token": claim_token},
        timeout=30,
    )


def poll_until_done(
    ctx: Ctx, claim_token: str, interval: int = 5, limit: int = 30
) -> requests.Response:
    for _ in range(limit):
        r = poll_claim(ctx, claim_token)
        error = (
            r.json().get("error")
            if r.headers.get("content-type", "").startswith("application/json")
            else None
        )
        if error == "authorization_pending":
            time.sleep(interval)
            continue
        if error == "slow_down":
            interval += 5
            time.sleep(interval)
            continue
        return r
    raise RuntimeError("claim polling timed out")


def start_claim(ctx: Ctx, claim_token: str) -> requests.Response:
    return requests.post(
        ctx.url("/agent/identity/claim"), json={"claim_token": claim_token}, timeout=30
    )


# ---------------------------------------------------------------------------
# Human side
# ---------------------------------------------------------------------------


class Human:
    def __init__(self, ctx: Ctx, email: str, password: str) -> None:
        self.ctx = ctx
        self.email = email
        self.s = requests.Session()
        self.s.get(ctx.url("/auth/login/"), timeout=30)
        # The login form needs the session test cookie that auth config sets.
        self.s.get(ctx.url("/api/0/auth/config/"), timeout=30)
        r = self.post_api("/api/0/auth/login/", {"username": email, "password": password})
        if r.status_code != 200:
            raise RuntimeError(f"login failed: {r.status_code} {r.text[:200]}")

    def csrf_token(self) -> str:
        # The devserver names the CSRF cookie "devserver-sc"; production uses "sc".
        return self.s.cookies.get("devserver-sc") or self.s.cookies.get("sc") or ""

    def csrf(self) -> dict[str, str]:
        return {"X-CSRFToken": self.csrf_token(), "Referer": self.ctx.base + "/"}

    def post_api(self, path: str, body: dict[str, Any]) -> requests.Response:
        return self.s.post(self.ctx.url(path), json=body, headers=self.csrf(), timeout=60)

    def device_context(self, user_code: str, claim: str) -> requests.Response:
        return self.s.get(
            self.ctx.url("/api/0/auth/oauth/device/context/"),
            params={"user_code": user_code, "claim": claim},
            timeout=30,
        )

    def approve(self, user_code: str, claim: str) -> requests.Response:
        r = self.s.get(
            self.ctx.url("/api/0/auth/oauth/device/"),
            params={"user_code": user_code, "claim": claim},
            timeout=30,
        )
        if r.status_code != 200:
            return r
        return self.post_api("/api/0/auth/oauth/device/", {"userCode": user_code, "op": "approve"})

    def claim_link(self, url: str) -> requests.Response:
        page = self.s.get(url, timeout=30)
        if page.status_code != 200:
            return page
        return self.s.post(
            url,
            data={"csrfmiddlewaretoken": self.csrf_token()},
            headers={"Referer": url},
            timeout=60,
        )


def make_human(ctx: Ctx, label: str) -> Human:
    email = f"claimer-{label}-{ctx.run_id}@example.com"
    password = secrets.token_urlsafe(18)
    ctx.admin(
        "getsentry createuser --no-superuser --no-input "
        f"--email {shlex.quote(email)} --password {shlex.quote(password)}"
    )
    return Human(ctx, email, password)


# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------


def split_claim_uri(verification_uri: str) -> str:
    return verification_uri.split("claim=", 1)[1]


def discovery(ctx: Ctx) -> None:
    r = requests.get(ctx.url("/auth.md"), timeout=30)
    check("GET /auth.md is markdown", r.status_code == 200 and "proof-of-work" in r.text.lower())
    meta = requests.get(ctx.url("/.well-known/oauth-authorization-server"), timeout=30).json()
    agent_auth = meta.get("agent_auth", {})
    check(
        "metadata advertises agent_auth",
        agent_auth.get("identity_types_supported") == ["anonymous"]
        and agent_auth.get("skill", "").endswith("/auth.md")
        and bool(agent_auth.get("identity_endpoint"))
        and bool(agent_auth.get("claim_endpoint")),
        str(agent_auth),
    )
    check("metadata lists claim grant", CLAIM_GRANT in meta.get("grant_types_supported", []))
    check("metadata lists jwt-bearer grant", JWT_BEARER in meta.get("grant_types_supported", []))


def pow_negatives(ctx: Ctx) -> None:
    r = register(ctx, None)
    check("no PoW is rejected", r.status_code == 400 and r.json()["error"] == "pow_required")
    challenge = requests.post(ctx.url("/api/0/agent/challenge/"), timeout=30).json()
    bogus = {"challenge": challenge["challenge"], "checkpoints": ["0" * 64] * challenge["segments"]}
    r = register(ctx, bogus)
    check("invalid PoW is rejected", r.status_code == 400 and r.json()["error"] == "pow_invalid")
    r = register(ctx, {"challenge": "forged", "checkpoints": ["0" * 64]})
    check(
        "forged challenge is rejected", r.status_code == 400 and r.json()["error"] == "pow_invalid"
    )


def code_claim_flow(ctx: Ctx) -> None:
    solution = get_pow(ctx)
    r = register(ctx, solution)
    if not check("register with PoW", r.status_code == 201, r.text[:200]):
        return
    reg = r.json()
    for key in (
        "registration_id",
        "identity_assertion",
        "assertion_expires",
        "claim_token",
        "claim_url",
        "expires_at",
    ):
        check(f"registration returns {key}", bool(reg.get(key)))
    check("registration returns no bare access_token", "access_token" not in reg)
    r = register(ctx, solution)
    check("reused PoW is rejected", r.status_code == 400 and r.json()["error"] == "pow_reused")

    r = exchange(ctx, reg["identity_assertion"])
    body = r.json()
    check(
        "assertion exchanges for a 1-hour token",
        r.status_code == 200
        and bool(body.get("access_token"))
        and 0 < body.get("expires_in", 0) <= 3600
        and not body.get("refresh_token"),
        r.text[:200],
    )
    token, org = body.get("access_token", ""), reg["organization"]
    r = exchange(ctx, reg["identity_assertion"])
    check("assertion can be exchanged again", r.status_code == 200, r.text[:200])
    r = exchange(ctx, reg["identity_assertion"][:-4] + "AAAA")
    check(
        "tampered assertion is rejected",
        r.status_code == 400 and r.json().get("error") == "invalid_grant",
        r.text[:200],
    )
    r = sandbox_status(ctx, token)
    check(
        "sandbox status is 404 before the project exists", r.status_code == 404, str(r.status_code)
    )

    r = requests.post(
        ctx.url("/api/0/agent/sandbox/"),
        json={"platform": "python"},
        headers=bearer(token),
        timeout=60,
    )
    if not check("create sandbox project", r.status_code == 201, r.text[:300]):
        return
    sandbox = r.json()
    project = sandbox["project"]
    check("sandbox key is rate limited to 1000", sandbox["rateLimit"]["count"] == 1000)
    setup = sandbox.get("setup") or {}
    check(
        "sandbox returns a Python setup snippet with the DSN",
        setup.get("install") == "pip install sentry-sdk"
        and sandbox["dsn"] in (setup.get("code") or ""),
        str(setup)[:200],
    )
    r = sandbox_status(ctx, token)
    check(
        "sandbox status reports no events yet",
        r.status_code == 200 and r.json().get("firstEventReceived") is False,
        r.text[:200],
    )
    r2 = requests.post(
        ctx.url("/api/0/agent/sandbox/"),
        json={"platform": "python"},
        headers=bearer(token),
        timeout=60,
    )
    check("sandbox is idempotent", r2.status_code == 200 and r2.json()["dsn"] == sandbox["dsn"])

    # Send a real error through the Python SDK.
    import sentry_sdk

    sentry_sdk.init(dsn=sandbox["dsn"], default_integrations=False)
    marker = f"agent-signup-e2e-{ctx.run_id}"
    arrived = False
    sends = 0
    for attempt in range(60):
        # Re-send once a minute in case the first event raced project setup.
        if attempt % 20 == 0:
            try:
                raise RuntimeError(marker)
            except RuntimeError as exc:
                sentry_sdk.capture_exception(exc)
            sentry_sdk.flush(timeout=10)
            sends += 1
        status = sandbox_status(ctx, token)
        if (
            status.status_code == 200
            and status.json().get("firstEventReceived")
            and any(marker in i.get("title", "") for i in status.json().get("recentIssues", []))
        ):
            arrived = True
            break
        time.sleep(3)
    check("SDK error shows up in sandbox status", arrived, f"last status {status.status_code}")
    out(f"       event arrived after {sends} send(s)")
    issues = requests.get(
        ctx.url(f"/api/0/projects/{org}/{project}/issues/"),
        params={"statsPeriod": "24h", "query": ""},
        headers=bearer(token),
        timeout=30,
    )
    check(
        "issues API lists the error too",
        issues.status_code == 200 and any(marker in i.get("title", "") for i in issues.json()),
        str(issues.status_code),
    )

    # The pre-claim token is boxed in.
    r = requests.get(ctx.url("/api/0/organizations/sentry/"), headers=bearer(token), timeout=30)
    check(
        "pre-claim token can't read another org",
        r.status_code in (401, 403, 404),
        str(r.status_code),
    )
    r = requests.get(
        ctx.url("/api/0/organizations/sentry/projects/"), headers=bearer(token), timeout=30
    )
    check(
        "pre-claim token can't list another org's projects",
        r.status_code in (401, 403, 404),
        str(r.status_code),
    )
    r = requests.post(
        ctx.url(f"/api/0/organizations/{org}/members/"),
        json={"email": f"invitee-{ctx.run_id}@example.com", "orgRole": "member"},
        headers=bearer(token),
        timeout=30,
    )
    check("pre-claim token can't invite members", r.status_code == 403, str(r.status_code))
    r = requests.post(
        ctx.url(f"/api/0/organizations/{org}/workflows/"),
        json={
            "name": "agent workflow",
            "enabled": True,
            "config": {},
            "triggers": {"logicType": "any", "conditions": []},
            "actionFilters": [],
        },
        headers=bearer(token),
        timeout=30,
    )
    check(
        "pre-claim token can't create alert workflows",
        r.status_code == 403,
        f"{r.status_code} {r.text[:120]}",
    )
    r = requests.post(
        ctx.url(f"/api/0/projects/{org}/{project}/keys/"),
        json={"name": "second key"},
        headers=bearer(token),
        timeout=30,
    )
    check(
        "sandbox flag blocks writes the token's scopes would allow",
        r.status_code == 403 and "sandbox" in r.text,
        f"{r.status_code} {r.text[:120]}",
    )

    # Before any claim attempt, polling is invalid.
    r = poll_claim(ctx, reg["claim_token"])
    check("poll before claim init is rejected", r.json().get("error") == "invalid_grant", r.text)

    # In-session claim.
    human = make_human(ctx, "code")
    r = start_claim(ctx, reg["claim_token"])
    if not check("start code claim", r.status_code == 200, r.text[:200]):
        return
    started = r.json()
    attempt = started["claim_attempt"]
    claim = split_claim_uri(attempt["verification_uri"])
    check("user code is device-style XXXX-XXXX", len(attempt["user_code"]) == 9)
    attempt_id = started.get("claim_attempt_id", "")
    check(
        "claim attempt id is random, not sequential",
        attempt_id.startswith("cla_") and len(attempt_id) == 28,
        attempt_id,
    )
    claim_token = started.get("claim_token", "")
    check(
        "claim start rotates the claim token",
        claim_token.startswith("clm_") and claim_token != reg["claim_token"],
    )
    r = poll_claim(ctx, reg["claim_token"])
    check("old claim token no longer polls", r.json().get("error") == "invalid_grant", r.text)
    r = start_claim(ctx, reg["claim_token"])
    check("old claim token can't start a claim", r.status_code == 400, str(r.status_code))
    r = poll_claim(ctx, claim_token)
    check(
        "poll is pending before approval", r.json().get("error") == "authorization_pending", r.text
    )

    r = human.device_context(attempt["user_code"], claim)
    check(
        "device page shows 'Claim sandbox <slug>'",
        r.status_code == 200 and r.json().get("agentClaim", {}).get("organizationSlug") == org,
        r.text[:200],
    )
    r = human.device_context(attempt["user_code"], "")
    check("claim code is rejected without its claim link", r.status_code == 400, str(r.status_code))

    r = human.approve(attempt["user_code"], claim)
    check(
        "human approves claim",
        r.status_code == 200 and r.json().get("stage") == "approved",
        r.text[:200],
    )

    time.sleep(5)
    r = poll_until_done(ctx, claim_token)
    upgraded = r.json().get("access_token")
    check("agent receives upgraded token", r.status_code == 200 and bool(upgraded), r.text[:200])
    if upgraded:
        check("upgraded token has post-claim scopes", "alerts:write" in r.json().get("scope", ""))
        r = requests.get(
            ctx.url(f"/api/0/organizations/{org}/"), headers=bearer(upgraded), timeout=30
        )
        check(
            "upgraded token reads the org", r.status_code == 200, f"{r.status_code} {r.text[:100]}"
        )
        r = requests.get(
            ctx.url("/api/0/organizations/sentry/"), headers=bearer(upgraded), timeout=30
        )
        check(
            "upgraded token stays scoped to the sandbox org",
            r.status_code in (401, 403),
            str(r.status_code),
        )
        r = requests.get(
            ctx.url(f"/api/0/organizations/{org}/members/"), headers=bearer(upgraded), timeout=30
        )
        owners = [m["email"] for m in r.json() if m.get("orgRole") == "owner"] if r.ok else []
        check("human is the only owner", owners == [human.email], str(owners))
    r = requests.get(ctx.url(f"/api/0/organizations/{org}/"), headers=bearer(token), timeout=30)
    check("pre-claim token is dead after claim", r.status_code == 401, str(r.status_code))
    r = exchange(ctx, reg["identity_assertion"])
    check(
        "assertion stops working after claim",
        r.status_code == 400 and r.json().get("error") == "invalid_grant",
        r.text[:200],
    )

    time.sleep(5)
    r = poll_claim(ctx, claim_token)
    check("claim grant can't be redeemed twice", r.json().get("error") == "invalid_grant", r.text)
    r = start_claim(ctx, claim_token)
    check("claimed claim_token can't start a new claim", r.status_code == 409, str(r.status_code))
    r = human.claim_link(started["claim_url"])
    check("claimed claim_token can't be used as a link", r.status_code == 410, str(r.status_code))


def lock_expiry_and_link_flow(ctx: Ctx) -> None:
    r = register(ctx, get_pow(ctx))
    if not check("register second agent", r.status_code == 201, r.text[:200]):
        return
    reg = r.json()
    token, org = access_token(ctx, reg), reg["organization"]
    human = make_human(ctx, "link")

    # Wrong codes lock the attempt after 5 tries. Reset the per-IP device lookup
    # budget (10/min) so it doesn't trip first.
    ctx.admin("getsentry django agent_signup reset-ratelimits")
    started = start_claim(ctx, reg["claim_token"]).json()
    claim_token, attempt = started["claim_token"], started["claim_attempt"]
    claim = split_claim_uri(attempt["verification_uri"])
    wrong = "BBBB-BBBB" if attempt["user_code"] != "BBBB-BBBB" else "CCCC-CCCC"
    statuses = [human.device_context(wrong, claim).status_code for _ in range(5)]
    check("wrong codes are rejected", all(s == 400 for s in statuses), str(statuses))
    r = human.device_context(attempt["user_code"], claim)
    check(
        "correct code fails after 5 wrong tries",
        r.status_code == 400,
        f"{r.status_code} {r.text[:120]}",
    )
    time.sleep(5)
    r = poll_claim(ctx, claim_token)
    check(
        "poll reports the locked attempt as expired",
        r.json().get("error") == "expired_token",
        r.text,
    )

    # Expired code.
    ctx.admin("getsentry django agent_signup reset-ratelimits")
    previous_url = started["claim_url"]
    started = start_claim(ctx, claim_token).json()
    claim_token, attempt = started["claim_token"], started["claim_attempt"]
    claim = split_claim_uri(attempt["verification_uri"])
    ctx.admin(
        f"getsentry django agent_signup expire-claim-code {shlex.quote(reg['registration_id'])}"
    )
    r = human.device_context(attempt["user_code"], claim)
    check(
        "expired code fails",
        r.status_code == 400 and "expired" in r.text.lower(),
        f"{r.status_code} {r.text[:120]}",
    )
    time.sleep(5)
    r = poll_claim(ctx, claim_token)
    check("poll reports expired code", r.json().get("error") == "expired_token", r.text)

    # Rotation retires earlier links; the latest one works.
    r = human.claim_link(reg["claim_url"])
    check("first claim link is dead after rotation", r.status_code == 410, str(r.status_code))
    r = human.claim_link(previous_url)
    check("previous claim link is dead after rotation", r.status_code == 410, str(r.status_code))

    # Link claim revokes the agent.
    r = human.claim_link(started["claim_url"])
    check("human claims by link", r.status_code == 200 and "Claimed" in r.text, f"{r.status_code}")
    r = requests.get(ctx.url(f"/api/0/organizations/{org}/"), headers=bearer(token), timeout=30)
    check("agent's token is dead after link claim", r.status_code == 401, str(r.status_code))
    time.sleep(5)
    r = poll_claim(ctx, claim_token)
    check(
        "agent polling after link claim gets access_denied",
        r.json().get("error") == "access_denied",
        r.text,
    )
    r = exchange(ctx, reg["identity_assertion"])
    check("assertion is dead after link claim", r.status_code == 400, str(r.status_code))
    r = human.claim_link(started["claim_url"])
    check("claim link can't be reused", r.status_code == 410, str(r.status_code))


def expiry_flow(ctx: Ctx) -> None:
    r = register(ctx, get_pow(ctx))
    if not check("register third agent", r.status_code == 201, r.text[:200]):
        return
    reg = r.json()
    token = access_token(ctx, reg)
    out = ctx.admin(
        f"getsentry django agent_signup expire --force {shlex.quote(reg['registration_id'])}"
    )
    check("expiry command expires the registration", "expired 1" in out, out.strip())
    r = requests.get(
        ctx.url(f"/api/0/organizations/{reg['organization']}/"),
        headers=bearer(token),
        timeout=30,
    )
    check("expired registration's token is dead", r.status_code == 401, str(r.status_code))
    r = exchange(ctx, reg["identity_assertion"])
    check("expired registration's assertion is dead", r.status_code == 400, str(r.status_code))
    r = start_claim(ctx, reg["claim_token"])
    check("expired registration can't be claimed", r.status_code == 410, str(r.status_code))
    status = ctx.admin(
        "getsentry django shell -c "
        + shlex.quote(
            "from sentry.models.organization import Organization; "
            f"print(Organization.objects.get(slug='{reg['organization']}').status)"
        )
    )
    check(
        "expired sandbox org is pending deletion",
        status.strip().endswith(("1", "2")),
        status.strip(),
    )


def ip_limit(ctx: Ctx) -> None:
    statuses = []
    for _ in range(6):
        r = register(ctx, get_pow(ctx))
        statuses.append(r.status_code)
        if r.status_code == 429:
            break
    check("per-IP registration limit trips", statuses[-1] == 429, str(statuses))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://localhost:8000")
    parser.add_argument("--box", default="agent-signup")
    args = parser.parse_args()
    ctx = Ctx(base=args.base.rstrip("/"), box=args.box)

    ctx.admin("getsentry django agent_signup reset-ratelimits")
    for scenario in (
        discovery,
        pow_negatives,
        code_claim_flow,
        lock_expiry_and_link_flow,
        expiry_flow,
        ip_limit,
    ):
        out(f"== {scenario.__name__}")
        try:
            scenario(ctx)
        except Exception:
            check(f"{scenario.__name__} raised", False, traceback.format_exc(limit=3))
            traceback.print_exc()

    failed = [name for name, ok, _ in RESULTS if not ok]
    out(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
