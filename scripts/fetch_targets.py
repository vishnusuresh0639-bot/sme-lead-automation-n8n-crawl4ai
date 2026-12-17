#!/usr/bin/env python3
"""Fetch real German Hausverwaltungen across NRW cities (Dortmund, Bochum, Essen,
Hagen, Witten, Unna, Recklinghausen, Wuppertal, Düsseldorf, Köln) using the
OpenStreetMap Overpass API, skipping domains already in targets.csv or sent_log.csv.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import json
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]

BLOCKED_DOMAINS = {
    "facebook.com", "fb.com", "instagram.com", "linkedin.com", "xing.com",
    "youtube.com", "youtu.be", "twitter.com", "x.com", "tiktok.com",
    "gelbeseiten.de", "immoscout24.de", "immobilienscout24.de", "immowelt.de",
    "immonet.de", "dasoertliche.de", "dastelefonbuch.de", "11880.com",
    "meinestadt.de", "golocal.de", "yelp.de", "yelp.com", "kununu.com",
    "northdata.de", "firmenwissen.de", "wikipedia.org", "google.com",
    "google.de", "maps.app.goo.gl", "goo.gl",
}

TARGET_CITIES_ORDER = [
    "dortmund", "bochum", "essen", "hagen", "witten",
    "unna", "recklinghausen", "wuppertal", "düsseldorf", "köln",
]

# Expanded NRW bounding box covering Dortmund, Ruhrgebiet, Wuppertal, Düsseldorf, Köln
NRW_BBOX = "50.83,6.65,51.70,7.95"

OVERPASS_QUERY = f"""
[out:json][timeout:60];
(
  nwr["office"="property_management"]["website"]({NRW_BBOX});
  nwr["office"="property_management"]["contact:website"]({NRW_BBOX});
  nwr["name"~"Hausverwaltung|Immobilienverwaltung|WEG-Verwaltung|Mietverwaltung|Grundstücksverwaltung",i]["website"]({NRW_BBOX});
  nwr["name"~"Hausverwaltung|Immobilienverwaltung|WEG-Verwaltung|Mietverwaltung|Grundstücksverwaltung",i]["contact:website"]({NRW_BBOX});
);
out center tags;
"""

USER_AGENT = "SMELeadFetcher/2.0 (+https://example.com; OSM Overpass)"


def query_overpass(query: str) -> dict:
    payload = urllib.parse.urlencode({"data": query}).encode("utf-8")
    last_err: Exception | None = None
    for endpoint in OVERPASS_ENDPOINTS:
        req = urllib.request.Request(
            endpoint,
            data=payload,
            headers={
                "User-Agent": USER_AGENT,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=65) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            last_err = exc
            print(f"[warn] Overpass endpoint failed ({endpoint}): {exc}", file=sys.stderr)
    raise RuntimeError(f"All Overpass endpoints failed: {last_err}")


def normalize_url(raw_url: str) -> tuple[str, str] | None:
    url = (raw_url or "").strip()
    if not url or " " in url:
        return None
    if not url.lower().startswith(("http://", "https://")):
        url = "https://" + url.lstrip("/")

    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None

    host = parsed.netloc.lower().split(":")[0].strip(".")
    if "." not in host:
        return None

    root_domain = host[4:] if host.startswith("www.") else host
    for blocked in BLOCKED_DOMAINS:
        if root_domain == blocked or root_domain.endswith("." + blocked):
            return None

    return f"{parsed.scheme}://{host}", root_domain


def load_existing_domains(paths: list[Path]) -> set[str]:
    domains: set[str] = set()
    for p in paths:
        if not p.exists():
            continue
        try:
            with p.open("r", encoding="utf-8", newline="") as fh:
                reader = csv.DictReader(fh)
                for row in reader:
                    for key in ("website_url", "domain", "email"):
                        val = (row.get(key) or "").strip()
                        if not val:
                            continue
                        if key == "email" and "@" in val:
                            dom = val.split("@", 1)[1].lower().strip()
                            if dom:
                                domains.add(dom[4:] if dom.startswith("www.") else dom)
                        else:
                            norm = normalize_url(val)
                            if norm:
                                domains.add(norm[1])
        except Exception as exc:
            print(f"[warn] Could not read {p}: {exc}", file=sys.stderr)
    return domains


def infer_city(tags: dict) -> str:
    city = (tags.get("addr:city") or tags.get("addr:town") or "").strip()
    if city:
        return city
    pc = (tags.get("addr:postcode") or "").strip()
    prefixes = [
        (("441", "442", "443"), "Dortmund"),
        (("447", "448"), "Bochum"),
        (("451", "452", "453"), "Essen"),
        (("580", "581"), "Hagen"),
        (("584",), "Witten"),
        (("594",), "Unna"),
        (("456",), "Recklinghausen"),
        (("421", "422", "423"), "Wuppertal"),
        (("402", "404", "405", "406"), "Düsseldorf"),
        (("506", "507", "508", "509", "510", "511"), "Köln"),
    ]
    for pref_tuple, name in prefixes:
        if pc.startswith(pref_tuple):
            return name
    return "NRW"


def check_url_active(candidate: dict) -> dict | None:
    url = candidate["website_url"]
    ctx = ssl.create_default_context()
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
            },
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=8, context=ctx) as resp:
                if 200 <= resp.status < 400:
                    fp = urllib.parse.urlparse(resp.geturl())
                    if fp.scheme in ("http", "https") and fp.netloc:
                        candidate["website_url"] = f"{fp.scheme}://{fp.netloc.lower()}"
                    return candidate
        except urllib.error.HTTPError as exc:
            if exc.code in (405, 403, 406) and method == "HEAD":
                continue
            return None
        except Exception:
            if method == "HEAD":
                continue
            return None
    return None


def main() -> int:
    data_dir = Path(__file__).resolve().parent.parent / "data"
    parser = argparse.ArgumentParser(description="Fetch German Hausverwaltungen across NRW.")
    parser.add_argument("--output", default=str(data_dir / "targets.csv"), help="Output CSV path")
    parser.add_argument("--sent-log", default=str(data_dir / "sent_log.csv"), help="Sent log CSV to skip")
    parser.add_argument("--limit", type=int, default=25, help="Number of new leads to fetch")
    parser.add_argument("--append", action="store_true", help="Append new leads to existing targets.csv")
    args = parser.parse_args()

    out_path = Path(args.output)
    sent_path = Path(args.sent_log)
    skip_domains = load_existing_domains([out_path, sent_path])
    print(f"Skipping {len(skip_domains)} already-known domains from targets.csv / sent_log.csv.", file=sys.stderr)

    data = query_overpass(OVERPASS_QUERY)
    elements = data.get("elements", [])
    print(f"Overpass returned {len(elements)} raw OSM elements.", file=sys.stderr)

    seen_domains = set(skip_domains)
    candidates: list[dict] = []

    for el in elements:
        tags = el.get("tags") or {}
        name = (tags.get("name") or "").strip()
        raw_url = tags.get("website") or tags.get("contact:website") or ""
        if not name or not raw_url:
            continue

        norm = normalize_url(raw_url)
        if not norm:
            continue
        clean_url, root_domain = norm
        if root_domain in seen_domains:
            continue
        seen_domains.add(root_domain)

        city = infer_city(tags)
        city_lower = city.lower()
        try:
            priority = TARGET_CITIES_ORDER.index(city_lower)
        except ValueError:
            priority = len(TARGET_CITIES_ORDER)

        candidates.append({
            "company_name": name,
            "website_url": clean_url,
            "city": city,
            "vertical": "Hausverwaltung",
            "_priority": priority,
        })

    candidates.sort(key=lambda c: (c["_priority"], c["city"], c["company_name"].lower()))

    active: list[dict] = []
    for i in range(0, len(candidates), 20):
        if len(active) >= args.limit:
            break
        batch = candidates[i : i + 20]
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
            for res in pool.map(check_url_active, batch):
                if res is not None:
                    active.append(res)
                    if len(active) >= args.limit:
                        break

    final_rows = active[: args.limit]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not (args.append and out_path.exists() and out_path.stat().st_size > 0)
    mode = "a" if args.append else "w"

    with out_path.open(mode, encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["company_name", "website_url", "city", "vertical"],
            quoting=csv.QUOTE_MINIMAL,
            lineterminator="\n",
        )
        if write_header:
            writer.writeheader()
        for row in final_rows:
            writer.writerow({k: row[k] for k in ("company_name", "website_url", "city", "vertical")})

    print(f"Wrote {len(final_rows)} new rows to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
