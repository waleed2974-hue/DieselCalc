# Driver Diesel Analyzer

Windows desktop app that turns pasted WhatsApp diesel messages into per-driver
consumption against a configurable norm scale. **Groq AI is optional**: it can
clean the paste, match unknown routes and explain the calculated results, but the
litres, norms and High/Watch/Normal statuses are always computed locally.

## Features

- **Three-step flow**: Paste → Clarify → Analyze, with a visible step indicator.
  Clarify is optional; known routes analyze fully offline.
- **AI message cleanup**: Groq returns a clean pattern that you can edit before
  analyzing. The raw paste is kept in History.
- **Deterministic norm analysis**: routes, aliases, back loads, waiting time and
  tolerance are applied locally. Every driver gets a norm range, actual litres,
  difference in litres and percent, and a High/Watch/Normal flag.
- **AI explanations only**: after the calculation, Groq may explain why a driver
  is flagged. Strict JSON is validated; a mismatch, timeout or invalid response
  falls back to the deterministic result with no AI text. AI never changes the
  numbers or statuses.
- **Destination manager**: add, edit, duplicate, enable/disable, delete and search
  destinations, or import/export CSV. Numeric and duplicate-name/alias validation
  runs before saving.
- **Trend prediction**: risk-sorted “likely high consumers” from saved days, with
  sparklines, average difference, High-day count and slope. Requires a minimum
  number of saved days (default 3) and says so when there is not enough data.
- **History**: open, compare two days, re-analyze with the current scale, or delete
  saved days. Re-analyzing asks before updating the saved copy.
- **Exports**: Excel, CSV and both charts as PNG. No API key is ever exported.
- **Modern UI**: summary cards, sortable/filterable table, selected-driver
  details, inline errors with retry, success toasts, empty states, light/dark
  theme saved locally, remembered window size and keyboard shortcuts.

## Run from source

```bat
python -m pip install -r requirements.txt
python app.py
```

Requirements: Python 3.10+ and the packages in `requirements.txt`.

## Build a single .exe

```bat
build.bat
```

Output: `dist\Driver Diesel Analyzer.exe` (windowed, no console). The build uses
`Driver Diesel Analyzer.spec`, bundles the icon assets and matplotlib data, and
the packaged app applies additive database migrations on first launch.

## How it works

### 1. Paste
Paste the raw WhatsApp diesel message and choose the saved day. `Ctrl+Enter`
analyzes from the Paste or Clarify step.

### 2. Clarify with AI (optional)
**Clarify with Groq AI** sends the whole paste to Groq and shows a clean,
editable pattern:

```text
Khurram Shahzad 430 liter
Al Ain Coca-Cola to DIP Techno Park
Back Load can pack to Al Ain
Al Ain Coca-Cola to DIP
Back Load crown to Al Ain
```

Edit any line if needed. **Analyze** uses exactly this text.

### 3. Analyze
The local parser and calculator run first. The app shows:

| Item | Meaning |
| --- | --- |
| Summary cards | Total actual, total norm, difference, High count, highest consumer |
| Results table | Driver, trips, norm range, actual, difference (L and %), status, notes |
| Status badge | Green Normal, Amber Watch, Red High — colour plus text/icon |
| Selected driver | Norm range, limits, warnings and top contributing trips |
| AI insight | Optional plain-language explanation, clearly labelled AI-generated |
| Trend watch | Risk-sorted drivers from saved days |
| Charts | Actual vs norm, and difference from norm (highest first) |

Every analysis is saved to History automatically. A later manual route fix
updates that saved day instead of creating a duplicate.

## Route matching

Matching is deterministic and runs in this order:

1. exact destination name,
2. exact alias,
3. fuzzy match (`difflib`, cutoff 0.8; substring containment is a strong hint),
4. Groq fallback for lines that are still unknown (only if a key is configured),
5. manual fix.

Groq route answers are cached in SQLite so the same line is never sent twice.
Unmatched lines appear in the results banner. **Fix routes** lets you choose a
route, save the destination text as an alias, or add a proposed new route to the
scale with its own norm.

## Status rules

- **Normal**: actual is below the Watch band.
- **Watch**: actual is within the configured margin below the High limit,
  including exactly at the High limit and exactly at the Watch limit.
- **High**: actual is strictly above `norm × (1 + tolerance%)`.

Tolerance and the Watch margin are editable in **Settings**. For a norm range,
the maximum is used for the High limit. Destination-specific back-load norms
override the global back-load range. Waiting adds
`allowance × wait hours ÷ hours-per-allowance` to the trip norm.

## Destination manager (Settings > Destinations)

| Field | Example |
| --- | --- |
| Route name | Al Ain Coca-Cola to DIP |
| Norm litres | 95 |
| Back-load norm | 60 (blank uses the global range) |
| Aliases | DIP, DIP Techno Park |
| Active | on / off |

Search matches names and aliases. **Duplicate** copies a destination under a new
name; aliases are left blank to avoid conflicts. CSV import accepts `name`/`route`
and `norm_litres`/`norm` headers, plus optional `back_load_norm_litres`, `aliases`
and `active`. Export writes the same columns.

Changing a destination affects the next Analyze. Existing saved days keep their
original results until you choose **Re-analyze** in History.

## Trend prediction

Trends use distinct saved days, not calendar days. The window is the last N saved
days (default 14) and at least M saved days are required (default 3). For each
driver the app computes:

- average difference from norm,
- number of High days in the window,
- linear slope of the difference over the window,
- a risk score (`average + 10 × High days + upward slope`).

Drivers are sorted by risk. Each row shows a sparkline and a plain-language label
such as “High on 4 of last 10 saved days, trending up”. An optional AI summary is
labelled **AI-generated** and only summarizes the already-computed statistics.

## Groq API key

Set your own key in **Settings**, or leave the field blank and set the
`GROQ_API_KEY` environment variable. `GROQ_MODEL` is also supported; the default
model is `openai/gpt-oss-120b`.

- The key is stored only in your local SQLite database, never in source, logs or
  exported Excel/CSV files.
- The key field is never pre-filled. Leave it blank to keep the current key.
- A key that older builds embedded is removed from the live database and from
  migration backups by a SHA-256 match, without storing the key in the source.
- **If a key was ever shared or committed, rotate it in the Groq console.**

Groq calls use timeouts and retries with backoff. Failures appear inline with a
Retry button. Route fallback is best-effort; local analysis always continues.

## Data location and migrations

The database lives at:

```text
%APPDATA%\DriverDieselAnalyzer\diesel_analyzer.db
```

It stores destinations, aliases, settings, the AI route cache, saved days and the
API key. Schema upgrades are additive and tracked in `schema_version`. Before the
first migration the app writes a timestamped backup next to the database
(`diesel_analyzer.backup-v<version>-<timestamp>.db`). Existing norms and history
are copied, never dropped or rewritten automatically.

## Tests

```bat
python test_parser.py
python test_analysis.py
python test_destinations.py
python test_db.py
python test_groq.py
python test_ui_smoke.py
```

Or run everything:

```bat
python run_tests.py
```

`test_ui_smoke.py` uses Qt’s offscreen platform and a temporary database, so it
does not touch real data or call Groq.

## Project layout

```text
app.py               entry point, --smoke-test, icon and Qt setup
models.py            dataclasses shared by all layers
parser.py            rule-based WhatsApp parsing
textutils.py         normalisation, back-load/wait detection
analysis.py          norm comparison, status rules, overage attribution, trends
destinations.py      destination CRUD, validation, CSV, matching
groq_client.py       Groq HTTP, retries, strict JSON, clarify/route/explain
pipeline.py          parse -> optional route fallback -> calculate
db.py                SQLite, additive migrations, backups, history
export.py            Excel/CSV/chart export
paths.py             AppData database path and bundled-resource lookup
ui/                  PySide6 screens, widgets, theme, charts and workers
test_*.py            automated tests
run_tests.py         runs every test file
build.bat            PyInstaller build
Driver Diesel Analyzer.spec
```

`core.py` remains as a compatibility facade for older imports and tests.

## Troubleshooting

- **Groq errors or timeouts**: the inline banner shows the reason and a Retry
  button. Known routes still analyze offline; unknown lines remain manual.
- **A route is never matched**: add it, with aliases, under Settings >
  Destinations, or use Fix routes after analysis.
- **Numbers look wrong**: check tolerance, Watch margin, back-load range, waiting
  settings and the destination norm. Re-analyze a saved day after changing them.
- **Trends say not enough data**: save at least the configured minimum number of
  distinct days (default 3), or lower the minimum in Settings.
- **The app does not start**: run `python app.py` from a terminal to see the
  readable startup error. The packaged build is windowed, so it shows a message
  box instead of a console.
#   D i e s e l C a l c  
 