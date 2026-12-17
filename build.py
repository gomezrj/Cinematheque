"""Build a local preview or the two public GitHub Pages files."""
import argparse
from datetime import date, datetime, timezone
import json
from pathlib import Path

from icalendar import Calendar, Event, Timezone

from fetch import CACHE, fetch
from programme import ZONE, event_data, programme

OUT = Path("output")
SITE = Path("site")
NAME = "Cinémathèque"


def parse_calendar(data):
    cal = Calendar.from_ical(data)
    events = cal.walk("VEVENT")
    if not events or any(e.errors for e in events):
        raise ValueError("Empty or invalid calendar")
    for key in ("UID", "X-CINEMATHEQUE-BROADCAST"):
        if len({str(e[key]) for e in events}) != len(events):
            raise ValueError(f"Repeated {key}")
    return events


def make_calendar(shows, records, now, previous=b"", *, snapshot=None):
    cal = Calendar()
    cal.add("prodid", "-//Local cinema programme//Cinémathèque Lausanne//EN")
    cal.add("version", "2.0")
    cal.add("calscale", "GREGORIAN")
    cal.add("x-wr-calname", NAME)
    cal.add("x-wr-timezone", ZONE.key)
    prior = parse_calendar(previous) if previous else []
    # Only the published subscription retains previously observed history.
    # Disappearing future screenings must fall out of the next complete feed.
    past = [e for e in prior if snapshot and e.start.astimezone(ZONE).date() < snapshot]
    upcoming = len(prior) - len(past)
    if snapshot and upcoming >= 12 and len(shows) * 2 < upcoming:
        raise ValueError("More than half the upcoming screenings disappeared. Check the programme before publishing.")
    year = min([shows[0].start.year] + [e.start.year for e in past])
    cal.add_component(Timezone.from_tzid(ZONE.key, first_date=date(year-1, 1, 1),
                                         last_date=date(shows[-1].end.year+2, 1, 1)))
    by_uid = {str(e["UID"]): e for e in prior}
    by_broadcast = {str(e["X-CINEMATHEQUE-BROADCAST"]): e for e in prior}
    by_slot = {(e.start, str(e["LOCATION"]), str(e["SUMMARY"])): e for e in prior}
    current = []
    for show, data in zip(shows, records, strict=True):
        key = "ticketack-" + show.ticket if show.ticket else "broadcast-" + show.broadcast
        uid = key + "@cinematheque-lausanne.local"
        location = data["venue"] + "\n" + data["address"]
        old = (by_uid.get(uid) or by_broadcast.get(show.broadcast)
               or by_slot.get((show.start, location, data["title"])))
        event = Event()
        event.add("uid", str(old["UID"]) if old else uid)
        event.add("x-cinematheque-broadcast", show.broadcast)
        event.add("summary", data["title"])
        event.add("dtstart", show.start)
        event.add("dtend", show.end)
        event.add("location", location)
        event.add("description", data["notes"])
        if show.has_event:
            event.add("categories", "Event")
        event.add("url", data["film"] if show.has_event else data["tickets"] or data["film"])
        event.add("transp", "TRANSPARENT")
        # Keep the same timestamp and revision for unchanged events.
        same = old is not None and all(old.get(k) == v for k, v in event.items())
        event.add("sequence", (int(old["SEQUENCE"]) + int(not same)) if old else 0)
        event.add("dtstamp", old.decoded("DTSTAMP") if same else now)
        current.append(event)
    # A rescheduled screening can cross the snapshot boundary.
    ids = {str(e["UID"]) for e in current}
    history = [e for e in past if str(e["UID"]) not in ids]
    for e in history + current:
        cal.add_component(e)
    result = cal.to_ical()
    check = parse_calendar(result)
    for event, show, data in zip(check[len(history):], shows, records, strict=True):
        if (event.start != show.start or event.end != show.end or event.end <= event.start
            or str(event["SUMMARY"]) != data["title"] or str(event["DESCRIPTION"]) != data["notes"]
            or event["TRANSP"] != "TRANSPARENT" or event.walk("VALARM")):
            raise ValueError(f"Round-trip failed for {show.film.title}")
    return result


def build(*, site=False):
    asof, shows = programme()
    records = [event_data(s) for s in shows]
    folder = SITE if site else OUT
    folder.mkdir(exist_ok=True)
    ics = folder / ("cinematheque.ics" if site else "Cinematheque.ics")
    result = make_calendar(shows, records, datetime.now(timezone.utc),
                           ics.read_bytes() if ics.exists() else b"", snapshot=asof if site else None)
    template = Path("preview.html").read_text(encoding="utf-8")
    payload = json.dumps(records, ensure_ascii=False).replace("<", r"\u003c")
    # Rebuilding an old snapshot locally must not reset the freshness warning.
    checked_at = datetime.fromtimestamp((CACHE / "list1.html").stat().st_mtime, timezone.utc)
    preview = (template.replace("__ASOF__", asof.isoformat())
               .replace("__CHECKED_AT__", checked_at.isoformat(timespec="seconds"))
               .replace("__RECORDS__", payload))
    files = [(ics, result), (folder / ("index.html" if site else "Preview.html"), preview.encode())]
    if not site:
        files.append((OUT / "Sample.ics", make_sample(result, asof, shows)))
    for path, data in files:
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
    print(f"{len(shows)} unique sessions, {sum(bool(s.ticket) for s in shows)} linked, "
          f"{sum(s.has_event for s in shows)} marked Event, "
          f"{sum(bool(s.shorts) for s in shows)} with shorts. Last date {records[-1]['date']}.")
    print("Saved", ", ".join(str(p) for p, _ in files))


def make_sample(result, asof, shows):
    # Share the exact events and UIDs with the full file. Use a small day
    # containing a variety of language/subtitle combinations when possible.
    dates = [s.start.date() for s in shows]
    day = next((d for d in dates if d > asof and dates.count(d) == 3), dates[0])
    example = Calendar.from_ical(result)
    example.subcomponents = [e for e in example.subcomponents
                             if e.name != "VEVENT" or e.start.date() == day]
    sample = example.to_ical()
    parse_calendar(sample)
    return sample


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--refresh", action="store_true", help="Download the public listings and ticket data again")
    p.add_argument("--site", action="store_true", help="Build the website and persistent subscription feed")
    args = p.parse_args()
    if args.refresh:
        fetch(refresh=True)
    build(site=args.site)
