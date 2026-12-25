#!/usr/bin/env python3
"""Read-only admission gate for the single, serialized RSS collection workflow."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
MSK = timezone(timedelta(hours=3))


def timestamp(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("GitHub timestamp without timezone")
    return dt


def skip_reason(now, editions, sha, live_sha, run_id, runs, get_artifacts):
    """Reuse only a completed, same-main-commit shortlist from this editorial day."""
    day = now.astimezone(MSK).date()
    if any(ed["date"] == day.isoformat() and ed["mode"] in ("reviewed", "no-news")
           for ed in editions):
        return "published edition already exists"
    if sha != live_sha:
        return "obsolete main commit"
    for run in runs:
        if (run["id"] == run_id or run["head_branch"] != "main"
                or run["event"] not in ("schedule", "workflow_dispatch")
                or timestamp(run["created_at"]).astimezone(MSK).date() != day):
            continue
        if run["status"] == "in_progress":
            # The concurrency group should have serialized execution. If the
            # API has not yet settled, do not risk doing another collection.
            raise RuntimeError("another collection still appears in progress")
        if (run["status"] != "completed" or run["conclusion"] != "success"
                or run["head_sha"] != sha
                or timestamp(run["run_started_at"]).astimezone(MSK).date() != day):
            continue
        for artifact in get_artifacts(run["id"]):
            if (artifact["name"] == "edition-shortlist"
                    and artifact["expired"] is False
                    and artifact["size_in_bytes"] > 0
                    and timestamp(artifact["created_at"]).astimezone(MSK).date() == day
                    and timestamp(run["run_started_at"]) <= timestamp(artifact["created_at"]) <= now
                    and timestamp(artifact["expires_at"]) > now):
                return f"verified existing shortlist in run {run['id']}"
    return None


def main():
    now = datetime.now(timezone.utc)
    local_start = now.astimezone(MSK).replace(hour=0, minute=0, second=0, microsecond=0)
    utc_start = local_start.astimezone(timezone.utc).isoformat()
    repo = os.environ["GITHUB_REPOSITORY"]
    sha = os.environ["GITHUB_SHA"]
    run_id = int(os.environ["GITHUB_RUN_ID"])
    token = os.environ["GH_TOKEN"]

    def api(path, **params):
        query = "?" + urlencode(params) if params else ""
        request = Request(f"https://api.github.com/repos/{repo}/{path}{query}", headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        with urlopen(request, timeout=15) as response:
            return json.load(response)

    def complete_page(path, key, **params):
        result = api(path, per_page=100, **params)
        items = result[key]
        if len(items) != result["total_count"]:
            raise RuntimeError("incomplete GitHub result; collection not admitted")
        return items

    editions = json.loads((ROOT / "data/editions.json").read_text(encoding="utf-8"))["editions"]
    live_sha = api("git/ref/heads/main")["object"]["sha"]
    runs = complete_page("actions/workflows/collect-editions.yml/runs", "workflow_runs",
                         branch="main", created=f">={utc_start}")
    reason = skip_reason(
        now, editions, sha, live_sha, run_id, runs,
        lambda prior_id: complete_page(f"actions/runs/{prior_id}/artifacts", "artifacts"),
    )
    print(reason or "collection admitted")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print(f"collect={'false' if reason else 'true'}", file=output)


if __name__ == "__main__":
    main()
