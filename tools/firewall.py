"""The host firewall's request limits for this project, as code. Prints the rules unless --apply or --remove is given.

    python3 tools/firewall.py                      # show the exact rules; sends nothing
    VERCEL_TOKEN=... VERCEL_TEAM_ID=... python3 tools/firewall.py --apply      # or --remove

vercel.json can only deny or challenge a request, so a rate limit cannot be declared there
(https://vercel.com/docs/vercel-firewall/vercel-waf/custom-rules). --apply sends the rules to the firewall API and
they take effect at once. A rule that is already there (same name) is updated, so running it twice is safe. If the second rule fails, the first
is put back as it was and the exit code is 1.

By hand instead: project > Firewall > Configure > New Rule. Name it as below; add the path conditions ("Starts with",
and "Does not start with" for the second rule); action Rate Limit, Fixed Window, the window and limit below, key IP
Address, then Too Many Requests (429). Save, Review Changes, Publish. To undo: delete the rule there and publish.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request

API = "https://api.vercel.com/v1/security/firewall/config"
PROJECT = "lca-check"


def _rule(name: str, description: str, conditions: list[dict], limit: int, window: int) -> dict:
    return {"name": name, "description": description, "active": True, "conditionGroup": [{"conditions": conditions}],
            "action": {"mitigate": {"action": "rate_limit", "rateLimit": {
                "algo": "fixed_window", "window": window, "limit": limit, "keys": ["ip"], "action": "rate_limit"}}}}


# "pre" (starts with) also covers /api/extract.py and /api/extract/, which "eq" would let past.
RULES = [
    _rule("lca-read-limit", "Reading route: 30 requests per 10 minutes per IP address",
          [{"type": "path", "op": "pre", "value": "/api/extract"}], 30, 600),
    _rule("lca-api-limit", "Other API routes, samples included: 200 requests per minute per IP address",
          [{"type": "path", "op": "pre", "value": "/api/"}, {"type": "path", "op": "pre", "neg": True, "value": "/api/extract"}], 200, 60),
]
NAMES = {r["name"] for r in RULES}


class Failed(Exception):
    pass


def _call(method: str, path: str, query: str, token: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(f"{API}{path}?{query}", method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read() or b"{}")


def _current(query: str, token: str, call) -> dict[str, dict]:
    """This project's rules by name. The answer has no rules when nothing was ever set."""
    config = call("GET", "/active", query, token)
    config = config.get("active", config) or {}
    return {r["name"]: r for r in config.get("rules") or []}


def _value(rule: dict) -> dict:
    return {k: rule[k] for k in ("name", "description", "active", "conditionGroup", "action") if k in rule}


def apply(token: str, team: str, call=_call) -> list[str]:
    """Add or update both rules. If one fails, put back what was there before and raise Failed."""
    query = urllib.parse.urlencode({"projectId": PROJECT, "teamId": team})
    before, done = _current(query, token, call), []
    for rule in RULES:
        old = before.get(rule["name"])
        try:
            call("PATCH", "", query, token, {"action": "rules.update" if old else "rules.insert", "id": old["id"] if old else None, "value": rule})
        except (OSError, ValueError) as e:
            raise Failed(f"{rule['name']} failed ({e}). {_undo(query, token, before, call)}") from None
        done.append(f"{'updated' if old else 'added'} {rule['name']}")
    return done


def _undo(query: str, token: str, before: dict[str, dict], call) -> str:
    try:
        for name, rule in _current(query, token, call).items():
            if name not in NAMES:
                continue
            if name in before:
                call("PATCH", "", query, token, {"action": "rules.update", "id": rule["id"], "value": _value(before[name])})
            else:
                call("PATCH", "", query, token, {"action": "rules.remove", "id": rule["id"], "value": None})
    except (OSError, ValueError) as e:
        return f"Undoing also failed ({e}): some rules may be in force. Look at the Firewall page, or run --remove."
    return "Nothing was left behind: the rules are as they were before."


def remove(token: str, team: str, call=_call) -> list[str]:
    """Remove both rules. Any other rule in the project is left alone."""
    query, done = urllib.parse.urlencode({"projectId": PROJECT, "teamId": team}), []
    for name, rule in _current(query, token, call).items():
        if name in NAMES:
            try:
                call("PATCH", "", query, token, {"action": "rules.remove", "id": rule["id"], "value": None})
            except (OSError, ValueError) as e:
                raise Failed(f"{name} could not be removed ({e}). Removed so far: {', '.join(done) or 'none'}.") from None
            done.append(f"removed {name}")
    return done or ["no rules of ours were there"]


def main(argv: list[str]) -> int:
    if argv not in (["--apply"], ["--remove"]):
        print(json.dumps(RULES, indent=2))
        print("Nothing was sent. --apply puts these rules in force; --remove takes them out.", file=sys.stderr)
        return 0 if not argv else 2
    token, team = os.environ.get("VERCEL_TOKEN"), os.environ.get("VERCEL_TEAM_ID")
    if not token or not team:
        print("Set VERCEL_TOKEN and VERCEL_TEAM_ID.", file=sys.stderr)
        return 2
    try:
        print("\n".join((apply if argv == ["--apply"] else remove)(token, team)))
    except (Failed, OSError, ValueError) as e:
        print(f"FAILED: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
