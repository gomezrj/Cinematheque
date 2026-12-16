"""Offline tests, including round trips through the iCalendar parser."""
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from unittest import TestCase, main

from bs4 import BeautifulSoup

from build import make_calendar, parse_calendar
from programme import Film, Show, ZONE, event_data, language_info, read_rows, sessions, show_date


class PrototypeTests(TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
        film = Film("Étoile, numéro 2", "https://live.cinematheque.ch/films/test",
                    "1984", 106, "v.o. s-t fr./all.", "35mm", "L. Test", ("A", "B"))
        self.show = Show(film, datetime(2026, 12, 17, 20, 30, tzinfo=ZONE),
                         "CAP 2", "CAP 2 – Capitole, Salle Lucienne Schnegg", "7", "1")
        self.record = event_data(replace(self.show, ticket=""))
        self.first = make_calendar([self.show], [self.record], self.now)

    def test_repeated_rows_and_different_performances(self):
        again = replace(self.show, start=self.show.start + timedelta(days=1), ticket="2", broadcast="9")
        self.assertEqual(sessions([self.show, self.show, again]), [self.show, again])
        data = make_calendar([self.show, again], [self.record]*2, self.now)
        self.assertEqual(len(parse_calendar(data)), 2)

    def test_event_marker_is_specific_to_one_screening(self):
        doc = BeautifulSoup("""
          <div><div><h3><a href="/films/test">Test</a></h3>
          <div class="film-facts"><span>88'</span></div></div>
          <table>
            <tr><td><span id="screeningEvent7">Je 17 décembre</span></td><td>14:30</td>
              <td><span id="broadcastLocation7" data-options='{"content":"CAP 1 – Capitole"}'>CAP 1</span></td></tr>
            <tr><td>Je 17 décembre</td><td>18:00</td>
              <td><span id="broadcastLocation8" data-options='{"content":"CAP 1 – Capitole"}'>CAP 1</span></td></tr>
          </table></div>""", "html.parser")
        shows = sessions(read_rows(doc, self.now.date()))
        self.assertEqual([s.has_event for s in shows], [True, False])
        data = [event_data(s) for s in shows]
        raw = make_calendar(shows, data, self.now)
        flagged, ordinary = parse_calendar(raw)
        self.assertEqual(flagged["SUMMARY"], ordinary["SUMMARY"])
        self.assertEqual(flagged["CATEGORIES"].to_ical(), b"Event")
        self.assertEqual(str(flagged["DESCRIPTION"]), "Event\n\n" + str(ordinary["DESCRIPTION"]))
        self.assertNotIn("CATEGORIES", ordinary)
        self.assertEqual(make_calendar(shows, data, self.now + timedelta(days=1), raw), raw)

    def test_event_removed_preserves_screening_id(self):
        marked = replace(self.show, ticket="", has_event=True)
        regular = replace(marked, has_event=False)
        raw = make_calendar([marked], [event_data(marked)], self.now)
        new = make_calendar([regular], [event_data(regular)], self.now + timedelta(hours=1), raw)
        session, = parse_calendar(new)
        self.assertEqual(session["UID"], parse_calendar(raw)[0]["UID"])
        self.assertEqual(session["SEQUENCE"], 1)
        self.assertNotIn("CATEGORIES", session)

    def test_unchanged_rebuild_is_identical(self):
        data = make_calendar([self.show], [self.record], self.now + timedelta(days=1), self.first)
        self.assertEqual(data, self.first)
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))
        self.assertLessEqual(max(map(len, data.splitlines())), 75)
        self.assertNotIn(b"VALARM", data)

    def test_changed_time_and_ticket_identity(self):
        previous = parse_calendar(self.first)[0]
        for changed in [replace(self.show, start=self.show.start + timedelta(hours=1)),
                        replace(self.show, ticket="3", broadcast="32"),
                        replace(self.show, ticket="")]:
            info = dict(self.record, notes="Changed detail")
            revised = make_calendar([changed], [info], self.now+timedelta(hours=1), self.first)
            new, = parse_calendar(revised)
            self.assertEqual(new["UID"], previous["UID"])
            self.assertEqual(new.start, changed.start)
            self.assertEqual(new["SEQUENCE"], 1)

    def test_duplicate_id_rejected(self):
        with self.assertRaisesRegex(ValueError, "Repeated UID"):
            make_calendar([self.show, self.show], [self.record]*2, self.now)

    def test_subscription_keeps_history_and_drops_cancelled_future_shows(self):
        next_day = replace(self.show, start=self.show.start+timedelta(days=1), ticket="2", broadcast="8")
        cancelled = replace(self.show, start=self.show.start+timedelta(days=2), ticket="3", broadcast="9")
        original = make_calendar([self.show, next_day, cancelled], [self.record]*3, self.now)
        day = next_day.start.date()
        updated = make_calendar([next_day], [self.record], self.now, original, snapshot=day)
        events = parse_calendar(updated)
        self.assertEqual([e.start for e in events], [self.show.start, next_day.start])
        self.assertEqual(updated, make_calendar([next_day], [self.record], self.now, updated, snapshot=day))

    def test_subscription_moves_an_event_across_the_snapshot_boundary(self):
        moved = replace(self.show, start=self.show.start+timedelta(days=1))
        updated = make_calendar([moved], [self.record], self.now, self.first, snapshot=moved.start.date())
        event, = parse_calendar(updated)
        self.assertEqual(event.start, moved.start)
        self.assertEqual(event["UID"], parse_calendar(self.first)[0]["UID"])

    def test_subscription_rejects_incomplete_programme(self):
        shows = [replace(self.show, start=self.show.start+timedelta(days=i),
                         ticket=str(i), broadcast=str(i)) for i in range(12)]
        old = make_calendar(shows, [self.record]*12, self.now)
        with self.assertRaisesRegex(ValueError, "disappeared"):
            make_calendar(shows[:2], [self.record]*2, self.now, old, snapshot=self.now.date())

    def test_opening_short(self):
        short = replace(self.show.film, minutes=12, title="Court", url="https://live.cinematheque.ch/films/short")
        event, = sessions([replace(self.show, film=short, ticket="", broadcast="8"), self.show])
        self.assertEqual(event.minutes, 118)
        self.assertEqual(event.end.strftime("%H:%M"), "22:28")
        self.assertIn("Opening short: Court", event_data(replace(event, ticket=""))["notes"])

    def test_overlap_requires_review(self):
        with self.assertRaisesRegex(ValueError, "overlapping"):
            sessions([self.show, replace(self.show, film=replace(self.show.film, url="other"))])

    def test_date_inference(self):
        day = self.now.date()
        self.assertEqual(show_date("Aujourd'hui", day), day)
        self.assertEqual(show_date("Ve 8 janvier", day), date(2027, 1, 8))
        self.assertEqual(show_date("Di 22 novembre", date(2027, 1, 1)), date(2026, 11, 22))
        with self.assertRaises(ValueError):
            show_date("Di 8 janvier", day)

    def test_summer_time_and_midnight(self):
        summer = replace(self.show, start=datetime(2027, 7, 3, 23, 30, tzinfo=ZONE))
        e, = parse_calendar(make_calendar([summer], [self.record], self.now))
        self.assertEqual(e.start.utcoffset(), timedelta(hours=2))
        self.assertEqual(e.end.day, 4)
        self.assertEqual(e.end.hour, 1)

    def test_languages(self):
        self.assertEqual(language_info("v.o. s-t fr./all.", {"Audio":"Anglais"}),
                         ("English", "French, German", ""))
        self.assertEqual(language_info("v.f.", {"Langue originale":"Anglais", "Audio":"Français"}),
                         ("French (dubbed)", "Not listed", ""))
        self.assertIn("unspecified", language_info("v.o.", {})[0])
        self.assertIn("differ", language_info("v.o. s-t fr.", {"Sous-titres":"Anglais"})[2])
        self.assertIn("Check audio", language_info("v.o. s-t fr.", {"Audio":"Français", "Sous-titres":"Français"})[2])


if __name__ == "__main__":
    main()
