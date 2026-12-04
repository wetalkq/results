# We Talk — Results

Private dashboard that shows every student's quiz answers from the
`we-talk.ru` lesson pages (repo: `wetalkq/classes`).

- No Google account or spreadsheet involved — a Google Apps Script Web
  App (already deployed, see `wetalkq/classes/shared/results-logger-apps-script.gs`)
  receives each quiz answer and commits it straight into this repo via
  the GitHub API.
- Data layout:
  - `results/index.json` — list of student names and which lessons each has answers for.
  - `results/<student>/<lesson>.json` — every answer that student gave in that lesson, in order.
- `index.html` is the dashboard page (published via GitHub Pages) — open the repo's Pages URL to browse by student, then by lesson.

Nothing here needs editing by hand; everything under `results/` is written automatically.
