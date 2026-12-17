"""Cloud runner for scheduled Instagram Graph API publishing (runs via GitHub Actions)."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

GRAPH = "https://graph.facebook.com/v27.0"
SCHED_FILE = Path(__file__).resolve().parent / "schedule.json"


def api_call(url: str, data: dict | None = None) -> dict:
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Meta API {e.code}: {e.read().decode()}") from e


def publish_reel(ig_user_id: str, token: str, item: dict) -> str:
    create_payload = {
        "media_type": "REELS",
        "video_url": item["video_url"],
        "caption": item["caption"],
        "share_to_feed": "true",
        "access_token": token,
    }
    if item.get("cover_url"):
        create_payload["cover_url"] = item["cover_url"]

    res = api_call(f"{GRAPH}/{ig_user_id}/media", create_payload)
    creation_id = res["id"]
    print(f"[{item['episode_id']}] Created container {creation_id}, polling processing...")

    for _ in range(36):
        st = api_call(f"{GRAPH}/{creation_id}?fields=status_code,status&access_token={urllib.parse.quote(token)}")
        code = st.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"[{item['episode_id']}] Container failed: {st}")
        time.sleep(5)
    else:
        raise TimeoutError(f"[{item['episode_id']}] Timed out waiting for Meta container processing.")

    pub = api_call(
        f"{GRAPH}/{ig_user_id}/media_publish",
        {"creation_id": creation_id, "access_token": token},
    )
    media_id = pub["id"]
    print(f"[{item['episode_id']}] Published! IG Media ID = {media_id}")
    return media_id


def main() -> None:
    token = os.environ["META_ACCESS_TOKEN"]
    ig_user_id = os.environ["META_IG_USER_ID"]
    if not SCHED_FILE.exists():
        print("No schedule.json found.")
        return

    items = json.loads(SCHED_FILE.read_text(encoding="utf-8"))
    now_utc = datetime.now(timezone.utc)
    # 25-minute forward window absorbs GitHub Actions cron trigger jitter
    cutoff = now_utc + timedelta(minutes=25)
    changed = False

    for item in items:
        if item.get("published"):
            continue
        due = datetime.fromisoformat(item["publish_at_ist"]).astimezone(timezone.utc)
        if due <= cutoff:
            media_id = publish_reel(ig_user_id, token, item)
            item["published"] = True
            item["ig_media_id"] = media_id
            item["published_at"] = now_utc.isoformat()
            changed = True
            time.sleep(4)
        else:
            print(f"[{item['episode_id']}] Queued for {item['publish_at_ist']} (not due yet)")

    if changed:
        SCHED_FILE.write_text(json.dumps(items, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
