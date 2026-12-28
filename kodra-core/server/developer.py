"""Developer Console aggregation (PR #104, torch-free).

One authoritative view over API projects, keys, account-wide
entitlement and metadata-only request logs. No prompts, responses
or secrets are ever stored in logs or returned here.
"""
from typing import Any, Dict, List, Optional


def filter_logs(logs: List[Dict[str, Any]], *, project_id=None,
                key_id=None, model=None, status=None,
                date_from=None, date_to=None,
                page: int = 1, page_size: int = 25) -> Dict[str, Any]:
    page = max(1, int(page or 1))
    page_size = min(100, max(1, int(page_size or 25)))

    def keep(log):
        if project_id and log.get("project_id") != project_id:
            return False
        if key_id and log.get("key_id") != key_id:
            return False
        if model and log.get("model") != model:
            return False
        if status:
            want = str(status).lower()
            code = int(log.get("status") or 0)
            if want == "success" and not 200 <= code < 300:
                return False
            if want == "failed" and code < 400:
                return False
            if want not in ("success", "failed") and str(code) != want:
                return False
        created = float(log.get("created_at") or 0)
        if date_from and created < float(date_from):
            return False
        if date_to and created > float(date_to):
            return False
        return True

    matched = [log for log in logs if keep(log)]
    matched.sort(key=lambda r: r.get("created_at") or 0, reverse=True)
    start = (page - 1) * page_size
    return {"logs": matched[start:start + page_size],
            "total": len(matched), "page": page,
            "page_size": page_size,
            "pages": max(1, (len(matched) + page_size - 1) // page_size)}


def overview_body(*, user: Dict[str, Any], entitlement: Dict[str, Any],
                  projects: List[Dict[str, Any]],
                  keys: List[Dict[str, Any]],
                  logs: List[Dict[str, Any]],
                  service_status: str = "operational") -> Dict[str, Any]:
    success = [l for l in logs if 200 <= int(l.get("status") or 0) < 300]
    failed = [l for l in logs if int(l.get("status") or 0) >= 400]
    latencies = [int(l["latency_ms"]) for l in logs
                 if isinstance(l.get("latency_ms"), (int, float))]
    recent = sorted(logs, key=lambda r: r.get("created_at") or 0,
                    reverse=True)[:10]
    return {
        "api_plan": entitlement["plan"],
        "subscription_status": user.get("api_subscription_status"),
        "monthly_quota": entitlement["monthly_quota"],
        "monthly_token_cap": entitlement["monthly_token_cap"],
        "rate_limit_per_minute": entitlement["rate_limit_per_minute"],
        "requests_used": entitlement["usage"]["requests"],
        "requests_remaining": entitlement["requests_remaining"],
        "total_tokens": entitlement["usage"]["total_tokens"],
        "tokens_remaining": entitlement["tokens_remaining"],
        "active_projects": len(projects),
        "active_keys": sum(1 for k in keys if not k.get("revoked_at")),
        "successful_requests": len(success),
        "failed_requests": len(failed),
        "average_latency_ms": (round(sum(latencies) / len(latencies))
                               if latencies else None),
        "recent_activity": recent,
        "service_status": service_status,
        "logs_note": ("Request logs cover requests made since logging "
                      "was enabled; monthly totals come from the "
                      "account entitlement service."),
    }
