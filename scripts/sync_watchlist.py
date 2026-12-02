#!/usr/bin/env python3
"""Copy a public Letterboxd watchlist into watchlist.json for Movie Matrix.

Runs on GitHub Actions (see .github/workflows/sync-watchlist.yml). Reads the
watchlist pages the same way a browser does, one page at a time with a pause
between them, and writes:

  watchlist.json    the films, in the same shape as the Letterboxd export
                    (name, year, boxd.it link), so the app keeps its cache
  sync-status.json  when the last sync ran and whether it worked

Only the Python standard library is used.
"""
import html
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

USER = sys.argv[1] if len(sys.argv) > 1 else "dividedsky"
OUT = sys.argv[2] if len(sys.argv) > 2 else "watchlist.json"
STATUS = "sync-status.json"
MAX_PAGES = 60
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-US,en;q=0.9",
}

POSTER_RE = re.compile(r'<div[^>]*data-component-class="LazyPoster"[^>]*>', re.S)
ATTR_RE = re.compile(r'data-([a-z-]+)=(?:"([^"]*)"|\'([^\']*)\')')
NAME_YEAR_RE = re.compile(r"^(.*) \((\d{4})\)$")


def now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def fetch(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def parse(page):
    films = []
    for tag in POSTER_RE.findall(page):
        attrs = {m.group(1): html.unescape(m.group(2) if m.group(2) is not None else m.group(3))
                 for m in ATTR_RE.finditer(tag)}
        full = attrs.get("item-name") or attrs.get("item-full-display-name") or ""
        if not full:
            continue
        m = NAME_YEAR_RE.match(full)
        name, year = (m.group(1), m.group(2)) if m else (full, "")
        lid = ""
        try:
            lid = json.loads(attrs.get("postered-identifier", "{}")).get("lid", "")
        except ValueError:
            pass
        slug = attrs.get("item-slug", "")
        uri = f"https://boxd.it/{lid}" if lid else f"https://letterboxd.com/film/{slug}/"
        films.append({"name": name, "year": year, "uri": uri})
    return films


def write_status(ok, message, count=None):
    """Only rewrites the file when the result changes, so quiet runs make no commits."""
    status = {"ok": ok, "message": message}
    if count is not None:
        status["count"] = count
    try:
        with open(STATUS, encoding="utf-8") as f:
            old = json.load(f)
        if {k: old.get(k) for k in status} == status and set(old) - {"since"} == set(status):
            return
    except (OSError, ValueError):
        pass
    status["since"] = now()
    with open(STATUS, "w", encoding="utf-8") as f:
        json.dump(status, f, indent=2)
        f.write("\n")


def main():
    films, seen = [], set()
    try:
        for n in range(1, MAX_PAGES + 1):
            url = f"https://letterboxd.com/{USER}/watchlist/" + (f"page/{n}/" if n > 1 else "")
            got = parse(fetch(url))
            new = [f for f in got if f["uri"] not in seen]
            if not new:
                break
            for f in new:
                seen.add(f["uri"])
            films.extend(new)
            time.sleep(2)
    except urllib.error.HTTPError as e:
        write_status(False, f"Letterboxd answered {e.code} on page {n}")
        print(f"Stopped: HTTP {e.code} on page {n}", file=sys.stderr)
        return 1
    except Exception as e:  # network trouble, timeouts
        write_status(False, f"Could not reach Letterboxd: {e}")
        print(f"Stopped: {e}", file=sys.stderr)
        return 1

    # Safety: never replace a good list with an empty or badly shrunk one.
    try:
        with open(OUT, encoding="utf-8") as f:
            previous = len(json.load(f).get("films", []))
    except (OSError, ValueError):
        previous = 0
    if not films or (previous and len(films) < previous * 0.6):
        write_status(False, f"Only found {len(films)} films (had {previous}); kept the old list")
        print("Refusing to overwrite with a much smaller list", file=sys.stderr)
        return 1

    films.reverse()  # Letterboxd lists newest first; the export lists oldest first
    try:
        with open(OUT, encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {}
    if old.get("films") != films:
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump({"user": USER, "synced": now(), "films": films}, f, ensure_ascii=False, indent=0)
            f.write("\n")
        print(f"Updated: {len(films)} films")
    else:
        print(f"No changes: {len(films)} films")
    write_status(True, "Synced", len(films))
    return 0


if __name__ == "__main__":
    sys.exit(main())
