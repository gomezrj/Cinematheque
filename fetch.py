"""Read only public programme listings and linked screening details, serially."""
import re
import time
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import URLError
from bs4 import BeautifulSoup

PROGRAMME = "https://live.cinematheque.ch/?interval=all"
TICKETS = "https://cinematheque.ticketack.com/screening/buy/"
TICKET_LINK = re.compile(re.escape(TICKETS) + r"(\d+)$")
CACHE = Path(".cache")


def soup(path):
    return BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")


def get(url, path, refresh=False):
    if path.exists() and not refresh:
        return
    for attempt in range(3):
        time.sleep(0.6 if not attempt else 5 * attempt)
        try:
            with urlopen(Request(url, headers={"User-Agent": "CinemathequeLocalCalendar/0.1"}), timeout=20) as r:
                data = r.read()
            if not data or b"</html>" not in data.lower():
                raise ValueError("Unexpected or incomplete response")
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(path)
            return
        except (URLError, TimeoutError, ValueError) as error:
            if attempt == 2:
                raise
            print(url, error, flush=True)


def page_number(doc):
    value = doc.find("span", string=re.compile(r"^\s*\d+ / \d+\s*$"))
    if not value:
        raise ValueError("Programme pagination missing")
    return tuple(map(int, value.text.split("/")))


def fetch(refresh=False):
    CACHE.mkdir(exist_ok=True)
    get(PROGRAMME, CACHE / "list1.html", refresh)
    count = page_number(soup(CACHE / "list1.html"))[1]
    ids = set()
    for i in range(1, count + 1):
        path = CACHE / f"list{i}.html"
        if i > 1:
            get(f"{PROGRAMME}&page={i}", path, refresh)
        doc = soup(path)
        if page_number(doc) != (i, count):
            raise ValueError(f"Unexpected programme page {i}. Please retry.")
        ids.update(TICKET_LINK.fullmatch(a["href"])[1] for a in doc.find_all("a", href=TICKET_LINK))
    print(f"{count} pages, {len(ids)} ticket links", flush=True)
    for i, ident in enumerate(sorted(ids), 1):
        get(TICKETS + ident, CACHE / f"{ident}.html", refresh)
        if i % 20 == 0:
            print(f"Screening {i} of {len(ids)}", flush=True)


if __name__ == "__main__":
    fetch()
