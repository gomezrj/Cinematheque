"""Turn the French programme and screening-specific ticket pages into sessions."""
import json
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fetch import CACHE, TICKET_LINK, TICKETS, page_number, soup

ZONE = ZoneInfo("Europe/Zurich")
MONTHS = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()
DAYS = "Lu Ma Me Je Ve Sa Di".split()
ADDRESS = "Avenue du Théâtre 6, 1005 Lausanne, Switzerland"
UNKNOWN = "Not specified"


def text(tag):
    return unicodedata.normalize("NFC", " ".join(tag.get_text(" ", strip=True).split()))


def show_date(label, asof):
    # The listing omits the year. Check the French weekday as well as proximity,
    # then cross-check against the absolute date on every linked ticket page.
    if label in ("Aujourd'hui", "Aujourd’hui"):
        return asof
    if label == "Demain":
        return asof + timedelta(days=1)
    weekday, day, month = label.split()
    options = []
    for year in range(asof.year - 1, asof.year + 2):
        try:
            d = date(year, MONTHS.index(month) + 1, int(day))
        except ValueError:
            continue
        if DAYS[d.weekday()] == weekday and abs((d - asof).days) < 300:
            options.append(d)
    if len(options) != 1:
        raise ValueError(f"Ambiguous listing date {label!r} relative to {asof}")
    return options[0]


@dataclass(frozen=True)
class Film:
    title: str
    url: str
    year: str
    minutes: int
    version: str
    medium: str
    director: str
    cycles: tuple
    status: str = ""


@dataclass(frozen=True)
class Show:
    film: Film
    start: datetime
    room: str
    venue: str
    broadcast: str
    ticket: str
    shorts: tuple = ()
    has_event: bool = False

    @property
    def minutes(self):
        return self.film.minutes + sum(s.minutes for s in self.shorts)

    @property
    def end(self):
        return (self.start.astimezone(ZoneInfo("UTC")) + timedelta(minutes=self.minutes)).astimezone(ZONE)


def read_film(link):
    info = link.parent.parent
    spans = info.select(".film-facts > span")
    facts = [text(x) for x in spans if not x.select_one("#requiredAge")]
    runtime = next(v for v in facts if re.fullmatch(r"\d+['’′]", v))
    year = next((v for v in facts if re.fullmatch(r"\d{4}(?:[-–/]\d{4})?", v)), "")
    medium = next((v for v in facts if re.fullmatch(r"DC|\d+mm", v)), "")
    version = next((v for v in facts if re.match(r"v\.|sonore|muet|s-t ", v, re.I)), "")
    by = info.find("b", string="De")
    director = text(by.find_next_sibling("span")) if by else ""
    if director == "Interlocuteur":
        director = ""
    cycles = tuple(dict.fromkeys(text(p) for p in info.find_all("p", recursive=False) if text(p)))
    title = text(link)
    sold = title.lower().endswith(" - complet")
    title = re.sub(r" - complet$", "", title, flags=re.I)
    title = re.sub(r" \(version (?:originale sous-titrée|française|anglaise sous-titrée)\)$", "", title)
    if not link["href"].startswith("/films/"):
        raise ValueError(f"Unexpected film URL for {title}")
    return Film(title, "https://live.cinematheque.ch" + link["href"], year,
                int(runtime[:-1]), version, medium, director, cycles, "Sold out" if sold else "")


def read_rows(doc, asof):
    links = doc.select("h3 a[href^='/films/']")
    if not links:
        raise ValueError("Film listings missing")
    count = 0
    for link in links:
        film = read_film(link)
        rows = link.parent.parent.parent.select("table tr")
        for tr in rows:
            count += 1
            label, clock, room = map(text, tr.find_all("td"))
            start = datetime.combine(show_date(label, asof), time.fromisoformat(clock), ZONE)
            loc = tr.select_one("[id^=broadcastLocation]")
            venue = json.loads(loc["data-options"])["content"]
            ident = loc["id"].removeprefix("broadcastLocation")
            if not ident.isdigit() or not venue.startswith(room + " – Capitole"):
                raise ValueError(f"Check screening venue or ID: {venue}, {ident}")
            ticket = ""
            if tr.a:
                match = TICKET_LINK.fullmatch(tr.a["href"])
                if not match:
                    raise ValueError(f"Unknown ticket link for {film.title}")
                ticket = match[1]
            # The programme marks the date of an individual special session.
            marker = tr.find(id="screeningEvent" + ident)
            yield Show(film, start, room, venue, ident, ticket, has_event=marker is not None)
    if count != len(doc.select("tr [id^=broadcastLocation]")):
        raise ValueError("Some programme rows were missed")


def sessions(rows):
    slots = defaultdict(dict)
    for row in rows:
        key = row.start, row.room
        existing = slots[key].get(row.film.url)
        if existing and existing != row:
            raise ValueError(f"Conflicting versions in slot {key}")
        slots[key][row.film.url] = row
    shows = []
    for key, films in sorted(slots.items()):
        items = sorted(films.values(), key=lambda r: r.film.minutes, reverse=True)
        main, *extras = items
        if extras and (any(s.ticket or s.film.minutes > 30 for s in extras) or main.film.minutes <= 30):
            raise ValueError(f"Check overlapping screenings at {key}")
        shows.append(replace(main, shorts=tuple(s.film for s in extras),
                             has_event=any(s.has_event for s in items)))
    return shows


def read_ticket(show):
    if not show.ticket:
        return {}
    doc = soup(CACHE / f"{show.ticket}.html")
    header = " ".join(text(p) for p in doc.select("p") if text(p).startswith(("Date ", "Début ", "Lieu ")))
    expected = [show.start.strftime("%d.%m.%Y"), show.start.strftime("%H:%M"), show.room]
    if not all(x in header for x in expected):
        raise ValueError(f"Ticket {show.ticket} differs from the programme: {header}")
    details = {}
    for label in doc.select(".details_title"):
        key, _, val = text(label.parent).partition(":")
        details[key.strip()] = val.strip()
    if not details:
        raise ValueError(f"Missing screening details for {show.ticket}")
    return details


def programme():
    front = CACHE / "list1.html"
    asof = datetime.fromtimestamp(front.stat().st_mtime, ZONE).date()
    count = page_number(soup(front))[1]
    rows = []
    for i in range(1, count + 1):
        doc = soup(CACHE / f"list{i}.html")
        if page_number(doc) != (i, count):
            raise ValueError(f"Incomplete snapshot at page {i}")
        rows.extend(read_rows(doc, asof))
    current = [r for r in rows if r.start.date() >= asof]
    shows = sessions(current)
    if not shows:
        raise ValueError("No current screenings")
    print(f"{asof}: {count} pages, {len(rows)} rows, {len(current)} from today, {len(shows)} sessions")
    return asof, shows


LANGUAGES = {
    "Français": "French", "Allemand": "German", "Italien": "Italian",
    "Japonais": "Japanese", "Anglais": "English", "Néerlandais": "Dutch",
    "Polonais": "Polish", "Hongrois": "Hungarian", "Hindi": "Hindi",
    "Espagnol": "Spanish", "Portugais": "Portuguese", "Arabe": "Arabic",
    "fr.": "French", "all.": "German", "it.": "Italian", "angl.": "English",
    "nl.": "Dutch", "esp.": "Spanish",
}


def languages(value):
    return ", ".join(LANGUAGES.get(v, v) for v in re.split(r"[,/]\s*", value) if v)


def language_info(version, ticket):
    audio = languages(ticket.get("Audio", ""))
    subs = languages(ticket.get("Sous-titres", ""))
    raw, _, subcode = version.partition(" s-t ")
    listed = languages(subcode)
    explicit = {"v.f.": "French", "v.o.fr": "French", "muet": "Silent"}.get(raw)
    flags = []
    if explicit and audio and audio != explicit:
        audio = f"{explicit} (programme) / {audio} (Ticketack)"
        flags.append("Audio differs between sources.")
    elif raw == "v.f.":
        audio = "French (dubbed)"
    elif explicit:
        audio = explicit
    elif not audio:
        audio = "Original version, language unspecified" if raw == "v.o." else UNKNOWN
        flags.append("Audio language unspecified.")
    elif raw == "v.o." and audio == subs:
        # This can be legitimate, but some records appear to repeat subtitle data.
        audio += " (per Ticketack)"
        flags.append("Check audio. Ticketack lists the same language for audio and subtitles. The programme only says original version.")
    if listed and subs and set(listed.split(", ")) != set(subs.split(", ")):
        subs = f"{listed} (programme) / {subs} (Ticketack)"
        flags.append("Subtitles differ between sources.")
    return audio, subs or listed or "Not listed", " ".join(flags)


def event_data(show):
    f = show.film
    audio, subs, warning = language_info(f.version, read_ticket(show))
    fields = [("Audio", audio), ("Subtitles", subs)]
    if f.director.startswith("Cours donné par "):
        fields.append(("Lecturer", f.director.removeprefix("Cours donné par ")))
    elif f.director:
        fields.append(("Director", f.director))
    if f.year:
        fields.append(("Year", f.year))
    fields.append(("Duration", f"{f.minutes} min"))
    if f.cycles:
        fields.append(("Cycle" if len(f.cycles) == 1 else "Cycles", " · ".join(f.cycles)))
    if f.medium:
        fields.append(("Format", "Digital cinema" if f.medium == "DC" else f.medium))
    if f.status:
        fields.append(("Availability", f.status))
    notes = ["\n".join(f"{key}: {value}" for key, value in fields)]
    if show.has_event:
        notes.insert(0, "Event")
    if warning and "unspecified" not in warning:
        notes.append(warning)
    shorts = []
    for short in show.shorts:
        a, sub, _ = language_info(short.version, {})
        block = [f"Opening short: {short.title} ({short.minutes} min)",
                 f"Director: {short.director or UNKNOWN}", f"Audio: {a}", f"Subtitles: {sub}"]
        if short.cycles != f.cycles and short.cycles:
            block.append("Cycle: " + " · ".join(short.cycles))
        block.append(short.url)
        shorts.append("\n".join(block))
    notes.extend(shorts)
    if shorts:
        notes.append(f"Combined running time: {show.minutes} min")
    ticket_url = TICKETS + show.ticket if show.ticket else ""
    notes.append("Film information: " + f.url)
    if ticket_url:
        notes.append("Tickets: " + ticket_url)
    return {
        "title": f.title, "date": show.start.date().isoformat(), "hasEvent": show.has_event,
        "start": show.start.strftime("%H:%M"), "end": show.end.strftime("%H:%M"),
        "room": show.room, "venue": show.venue, "address": ADDRESS,
        "fields": dict(fields), "shorts": shorts, "warning": warning,
        "film": f.url, "tickets": ticket_url, "notes": "\n\n".join(notes),
    }
