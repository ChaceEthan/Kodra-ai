"""
Kodra pricing safety: credits + hard provider spend cap (torch-free).

Isaac's chosen pricing (2026-12-26): Pro $19/mo and Team $49/mo for
BOTH products, with generous credits but a hard cap so a customer who
uses everything they bought can never cost more than they paid:

- Kodra app: Free 50 credits/mo, Pro 400, Team 1200.
  Ask = 1 credit, Ask Deep Think = 3 (two reasoning passes), Run = 5, Build = 5, GitHub Fix = 10. Greetings are free.
  Hard estimated provider-spend cap: Free $0.50, Pro $7, Team $18
  per UTC month. After Paddle (5% + $0.50) Pro nets $17.55 and Team
  nets $46.05, so worst-case margin stays >= $10.55 / $28.05 before
  fixed hosting.
- Kodra API caps live in server/public_api.py PLANS (requests OR
  tokens, whichever first).

Metering is a conservative estimate, not a provider invoice: tokens
are estimated at ~4 chars/token from the actual prompt/response
lengths of every provider step (fallback steps included, since the
wrapper sits outside the whole provider chain), priced at Gemini
Flash-Lite rates ($0.30/1M input, $2.50/1M output) with a 25% safety
buffer for retries/thinking tokens we cannot see. Before paid work
starts we RESERVE the action's worst-case cost; if credits or the
spend cap cannot cover the reservation the work never starts. After
the work we settle the reservation down to the metered estimate.
Usage is stored on the user record (app_usage) through the existing
storage backend, so it persists in Postgres and resets by UTC month
(a new month key starts at zero; old months are pruned).
"""
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

# Gemini Flash-Lite list rates, USD per 1M tokens.
INPUT_USD_PER_1M = 0.30
OUTPUT_USD_PER_1M = 2.50
# Buffer for provider retries / thinking tokens not visible here.
SAFETY_FACTOR = 1.25

ACTION_CREDITS = {"ask": 1, "ask_deep": 3, "run": 5, "build": 5, "github_fix": 10}
# Worst-case estimated provider cost reserved before an action starts.
# GitHub Fix: ~20 steps of large context (safety-check scenario $0.80).
ACTION_RESERVE_USD = {"ask": 0.05, "ask_deep": 0.15, "run": 0.30, "build": 0.30, "github_fix": 0.90}

APP_PLAN_LIMITS: Dict[str, Dict[str, Any]] = {
    "free": {"credits_per_month": 50, "spend_cap_usd": 0.50},
    "pro": {"credits_per_month": 400, "spend_cap_usd": 7.0},
    "team": {"credits_per_month": 1200, "spend_cap_usd": 18.0},
}

CREDITS_EXHAUSTED_MESSAGE = (
    "You've used this month's Kodra credits. They reset on the 1st "
    "(UTC) — or open Billing to upgrade for more."
)


def month_key(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m")


def estimate_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4) if text else 0


def estimate_cost_usd(input_tokens: int, output_tokens: int) -> float:
    raw = (input_tokens * INPUT_USD_PER_1M
           + output_tokens * OUTPUT_USD_PER_1M) / 1_000_000
    return raw * SAFETY_FACTOR


def plan_limits(app_plan: Optional[str]) -> Dict[str, Any]:
    return APP_PLAN_LIMITS.get((app_plan or "free").lower(),
                               APP_PLAN_LIMITS["free"])


def month_usage(user: Dict[str, Any],
                month: Optional[str] = None) -> Dict[str, Any]:
    usage = (user.get("app_usage") or {}).get(month or month_key()) or {}
    return {
        "credits_used": int(usage.get("credits_used", 0)),
        "spend_usd": float(usage.get("spend_usd", 0.0)),
        "actions": dict(usage.get("actions") or {}),
    }


def usage_summary(user: Dict[str, Any],
                  month: Optional[str] = None) -> Dict[str, Any]:
    """Public credits summary for the UI. Never exposes spend dollars
    to normal users — only credits, which are the product unit."""
    limits = plan_limits(user.get("app_plan"))
    used = month_usage(user, month)
    total = int(limits["credits_per_month"])
    return {
        "month": month or month_key(),
        "credits_total": total,
        "credits_used": used["credits_used"],
        "credits_remaining": max(0, total - used["credits_used"]),
        "action_credits": dict(ACTION_CREDITS),
    }


BUILD_MODES = ("auto", "plan")


def build_mode_error(mode: Any, plan_approved: Any) -> Optional[str]:
    """Plan First must never generate code before approval (PR #108).
    Auto Build plans internally and needs no approval. Returns a
    user-safe error, or None when generation may start."""
    if mode not in BUILD_MODES:
        return "Choose Auto Build or Plan First, then try again."
    if mode == "plan" and plan_approved is not True:
        return ("Review and approve the plan before building. "
                "No credits were charged.")
    return None


def _requests(usage: Dict[str, Any]) -> Dict[str, Any]:
    requests = usage.setdefault("requests", {})
    if not isinstance(requests, dict):
        requests = {}
        usage["requests"] = requests
    return requests


def _prune(record: Dict[str, Any], keep_month: str) -> Dict[str, Any]:
    usage = record.setdefault("app_usage", {})
    for key in list(usage):
        if key != keep_month:
            del usage[key]
    return usage.setdefault(keep_month, {
        "credits_used": 0, "spend_usd": 0.0, "actions": {}})


def reserve_transition(action: str, month: Optional[str] = None,
                       request_id: Optional[str] = None):
    """Storage transition: check credits + spend cap, deduct credits
    and reserve worst-case spend. Returns (summary, changed, error)
    in the mutate_user convention; error is a PublicApiError."""
    from server.public_api import PublicApiError

    month = month or month_key()
    credits = ACTION_CREDITS[action]
    reserve = ACTION_RESERVE_USD[action]

    def transition(record):
        if record is None:
            return None, False, PublicApiError(
                401, "login_required", "Log in to Kodra first.")
        limits = plan_limits(record.get("app_plan"))
        usage = _prune(record, month)
        # Idempotency (PR #108): the same build attempt submitted
        # twice (double tap, refresh resend, repeated request) is
        # refused with no second charge while it is running or
        # after it completed. A refunded failure may retry with
        # the same id and is charged exactly once.
        if request_id:
            prior = _requests(usage).get(request_id) or {}
            if prior.get("status") in ("reserved", "completed"):
                return None, False, PublicApiError(
                    409, "duplicate_build",
                    "This request was already submitted, so it was "
                    "not charged again.")
        if (usage["credits_used"] + credits
                > limits["credits_per_month"]
                or usage["spend_usd"] + reserve
                > limits["spend_cap_usd"] + 1e-9):
            return None, False, PublicApiError(
                429, "credits_exhausted", CREDITS_EXHAUSTED_MESSAGE)
        usage["credits_used"] += credits
        usage["spend_usd"] = round(usage["spend_usd"] + reserve, 6)
        usage["actions"][action] = usage["actions"].get(action, 0) + 1
        if request_id:
            import time as _time
            requests = _requests(usage)
            prior = requests.get(request_id) or {}
            requests[request_id] = {
                "status": "reserved", "action": action,
                "attempts": int(prior.get("attempts", 0)) + 1,
                "at": _time.time()}
            # Bound the idempotency ledger on the user record.
            if len(requests) > 50:
                for key in sorted(requests,
                                  key=lambda k: requests[k].get("at", 0)
                                  )[:len(requests) - 50]:
                    del requests[key]
        return usage_summary(record, month), True, None

    return transition


def settle_transition(action: str, actual_cost_usd: float,
                      refund_credits: bool = False,
                      month: Optional[str] = None,
                      request_id: Optional[str] = None):
    """Replace the reservation with the metered estimate (never above
    the reservation, so the hard cap checked at reserve time holds).
    refund_credits is for work that never started (busy/missing
    token); spend then settles to the metered cost, usually 0."""
    month = month or month_key()
    reserve = ACTION_RESERVE_USD[action]
    settled = max(0.0, min(float(actual_cost_usd), reserve))

    def transition(record):
        if record is None:
            return None, False, None
        usage = _prune(record, month)
        usage["spend_usd"] = round(
            max(0.0, usage["spend_usd"] - reserve + settled), 6)
        if refund_credits:
            usage["credits_used"] = max(
                0, usage["credits_used"] - ACTION_CREDITS[action])
            count = usage["actions"].get(action, 0)
            if count > 1:
                usage["actions"][action] = count - 1
            elif count == 1:
                del usage["actions"][action]
        if request_id:
            import time as _time
            entry = _requests(usage).setdefault(request_id, {})
            entry.update(status="failed" if refund_credits else "completed",
                         action=action, at=_time.time())
        return usage_summary(record, month), True, None

    return transition


class MeteringProvider:
    """Wraps any agent provider and meters every complete() call —
    including fallback steps, because the wrapper sits outside the
    whole chain. Duck-typed like agent.providers.ModelProvider."""

    def __init__(self, inner: Any):
        self.inner = inner
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    @property
    def is_external(self) -> bool:
        return bool(getattr(self.inner, "is_external", False))

    def has_trained_checkpoint(self) -> bool:
        fn = getattr(self.inner, "has_trained_checkpoint", None)
        return bool(fn()) if callable(fn) else False

    def complete(self, system_prompt: str,
                 messages: List[Dict[str, str]]) -> str:
        prompt_chars = len(system_prompt or "") + sum(
            len(str(m.get("content") or "")) for m in messages or [])
        self.calls += 1
        self.input_tokens += (prompt_chars + 3) // 4 if prompt_chars else 0
        output = self.inner.complete(system_prompt, messages)
        self.output_tokens += estimate_tokens(output or "")
        return output

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @property
    def cost_usd(self) -> float:
        return estimate_cost_usd(self.input_tokens, self.output_tokens)
