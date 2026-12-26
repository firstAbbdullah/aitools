"""The admin's numbers: who uses the platform, which tools, and the subscriptions to follow up.
Counts only, never one person's activity; nothing leaves the server."""
from datetime import datetime, timedelta, timezone

import billing
import db
import storage

TOOL_EVENTS = ("process", "export_xlsx", "export_pdf", "export_docx", "export_pptx", "preview", "sample", "batch", "files_repeat")


def _since(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


def _active(conn, days: int) -> int:
    """Accounts that did something in the last `days`: a sign-in, a use of a signed-in device, or a logged action."""
    since = _since(days)
    return conn.execute("""SELECT COUNT(*) FROM (SELECT user_id FROM user_devices WHERE last_seen>=?
                           UNION SELECT user_id FROM audit_log WHERE created_at>=?
                           UNION SELECT id FROM users WHERE last_login>=?)""", (since, since, since)).fetchone()[0]


def report(tool_names: dict[str, str]) -> dict:
    now = datetime.now(timezone.utc)
    soon = (now + timedelta(days=30)).isoformat(timespec="seconds")
    nows = now.isoformat(timespec="seconds")
    with db.connect() as conn:
        users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        active = {k: _active(conn, d) for k, d in (("day", 1), ("week", 7), ("month", 30))}
        signups = {r[0]: r[1] for r in conn.execute(
            "SELECT substr(created_at, 1, 10), COUNT(*) FROM users WHERE created_at>=? GROUP BY 1", (_since(30),))}
        subs = [dict(r) for r in conn.execute("""SELECT s.plan, s.ends, u.username, u.full_name FROM subscriptions s
                                                 JOIN users u ON u.id=s.user_id WHERE s.ends>?""", (nows,))]
    schools = billing.list_schools()
    live = [s for s in schools if s["active"]]
    by_plan: dict[tuple, int] = {}  # (plan, kind) -> how many
    for s in subs:
        by_plan[(s["plan"], "school")] = by_plan.get((s["plan"], "school"), 0) + 1
    for s in live:
        key = (s["plan"], s.get("kind", "school"))
        by_plan[key] = by_plan.get(key, 0) + 1
    # a year's worth at today's prices (not what was paid: codes may be given free or discounted)
    revenue = sum(billing.PLANS.get(k, {}).get("price", 0) * n for (k, _), n in by_plan.items())
    expiring = sorted(
        [{"kind": "user", "name": s["full_name"] or s["username"], "username": s["username"],
          "plan": billing.PLANS.get(s["plan"], {}).get("name", s["plan"]), "ends": s["ends"]} for s in subs if s["ends"] <= soon]
        + [{"kind": "org", "name": s["name"], "username": s["principal"], "plan": s["name_plan"], "ends": s["ends"]}
           for s in live if s["ends"] <= soon], key=lambda x: x["ends"])

    st = storage.stats()
    tools = []
    for tid, ev in (st.get("tools") or {}).items():
        n = sum(ev.get(k, 0) for k in TOOL_EVENTS)
        if n:
            tools.append({"id": tid, "name": tool_names.get(tid, tid), "uses": n, "exports": sum(v for k, v in ev.items() if k.startswith("export_"))})
    totals = st.get("totals") or {}
    if totals.get("portfolio_build"):
        tools.append({"id": "portfolio", "name": "ملف الإنجاز", "uses": totals.get("portfolio_build", 0), "exports": totals.get("portfolio_build", 0)})
    tools.sort(key=lambda t: -t["uses"])
    unused = sorted(name for tid, name in tool_names.items() if not any(t["id"] == tid for t in tools))

    daily = st.get("daily") or {}
    days = []
    for i in range(29, -1, -1):
        d = (now - timedelta(days=i)).strftime("%Y-%m-%d")
        days.append({"day": d, "visits": (daily.get(d) or {}).get("visits", 0), "signups": signups.get(d, 0)})
    return {"users": users, "active": active, "days": days, "tools": tools, "unused": unused,
            "subs": {"people": len(subs), "orgs": len([s for s in live if s.get("kind", "school") != "institute"]),
                     "institutes": len([s for s in live if s.get("kind") == "institute"]),
                     "by_plan": [{"plan": billing.plan_name(k, kind), "n": n} for (k, kind), n in sorted(by_plan.items(), key=lambda x: -x[1])],
                     "revenue": revenue, "expiring": expiring}}
