# Cinémathèque · Lausanne

An unofficial, searchable schedule and iCalendar subscription for the [Cinémathèque suisse](https://live.cinematheque.ch/?interval=all). It combines the public programme with screening details from the cinema's Ticketack pages. Check the linked film or ticket page for last-minute changes.

## Subscribe

On the published website, choose **Subscribe → Open in Apple Calendar**. On Mac, choose **iCloud** for Location if you want the subscription on your iPhone as well. Alternatively, paste the link from **Copy** into **File → New Calendar Subscription**. Subscribe once. Importing files separately can add duplicate copies. [Apple’s instructions](https://support.apple.com/en-us/102301)

All screenings are included regardless of search filters. They appear as free time and contain no alarms. The calendar app controls its refresh interval and default notifications.

## How it updates

The workflow in `.github/workflows/publish.yml` runs twice a day at 04:23 and 10:37 UTC (05:23 and 11:37 in Swiss winter, 06:23 and 12:37 in summer). Both runs independently refresh the full programme. Editing the workflow on main also starts an immediate run. You can still start it manually. It uses a standard Linux runner and GitHub's built-in workflow token. No calendar account, custom secrets or paid hosting are needed for a public GitHub Free repository.

1. Select **Settings → Pages → Build and deployment → Source → GitHub Actions**. [GitHub Pages setup](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)
2. Open **Actions → Update calendar and website → Run workflow**. Use the default branch and confirm. Both jobs should turn green. The deployment links to the site. [Manual run instructions](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)
3. The job runs tests, reads the listings and linked screenings, and checks the calendar. It commits the two generated files when they change. GitHub Pages serves only `site/index.html` and `site/cinematheque.ics` at the website root. The feed URL ends in `/cinematheque.ics` with no `site/` segment.

The previous feed provides event identifiers, revisions and past sessions. Keep it in the repository. The website uses Lausanne time to hide earlier dates and highlight the next start. It keeps earlier screenings from today available to browse. The footer shows the time of the last programme check and a warning appears after 48 hours. The calendar retains history. Missing future sessions drop out of a complete new listing. The job stops before deploying if validation fails, including if more than half of at least twelve previously upcoming shows disappear at once. The last deployed site remains available. Review the failed step in Actions, compare the official programme and retry after a temporary outage. Source layout changes may require updating the parser.

In Actions, look for **Update programme (schedule)** with green build and deploy jobs. A run labelled **push** or **workflow_dispatch** verifies the workflow but does not confirm that the timer fired. Runs may be delayed or skipped. GitHub can [disable scheduled runs after 60 days of repository inactivity](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule). If this happens, use **Actions → Update calendar and website → Enable workflow**, then run it manually.

## Screening details

- The film title stays in the event title. Audio, subtitles, director, running time, cycle, format and links appear in the notes when available.
- **Event** comes from the cinema's marker for that specific session. The main link opens the film page for details.
- **Check audio** shows missing or potentially ambiguous audio metadata. “Not listed” does not establish the absence of subtitles.
- A short of up to 30 minutes that shares a feature's start time and room without its own ticket goes into the feature's notes. End times include that short and exclude discussions, introductions and breaks.
- Local times use Europe/Zurich. The calendar matches ongoing events by ticket ID, programme ID or the same title, time and room. A simultaneous change of all these attributes can look like a new event.

## Local development

Use Python 3.14 and run these commands from the project directory.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest -v
.venv/bin/python build.py --refresh --site
```

The first build needs internet access. Subsequent builds can omit `--refresh` to reuse the downloaded snapshot. Omit `--site` for the offline preview, one-day sample and standalone calendar in `output/`. Keep `.venv/`, `.cache/`, `__pycache__/` and `output/` local.
