<div align="center">

<img src="assets/app_icon.png" alt="Driver Diesel Analyzer" width="120" />

# ⛽ Driver Diesel Analyzer

### Turn messy WhatsApp diesel messages into clear, per-driver fuel insights — in seconds.

<p>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/PySide6-Qt%20GUI-41CD52?style=for-the-badge&logo=qt&logoColor=white" alt="PySide6" />
  <img src="https://img.shields.io/badge/Windows-Desktop-0078D6?style=for-the-badge&logo=windows&logoColor=white" alt="Windows" />
  <img src="https://img.shields.io/badge/SQLite-Local%20DB-003B57?style=for-the-badge&logo=sqlite&logoColor=white" alt="SQLite" />
  <img src="https://img.shields.io/badge/Groq%20AI-Optional-F55036?style=for-the-badge&logo=lightning&logoColor=white" alt="Groq AI optional" />
</p>

<p>
  <a href="#-quick-start">Quick start</a> •
  <a href="#-features">Features</a> •
  <a href="#-how-it-works">How it works</a> •
  <a href="#-route-matching">Route matching</a> •
  <a href="#-status-rules">Status rules</a> •
  <a href="#-tests">Tests</a> •
  <a href="#-troubleshooting">Troubleshooting</a>
</p>

</div>

---

## 💡 What is it?

**Driver Diesel Analyzer** is a Windows desktop app for fleet teams. Paste the day's
WhatsApp diesel report, and it calculates every driver's consumption against a
configurable **norm scale** — then flags who is <kbd>🟢 Normal</kbd>, <kbd>🟡 Watch</kbd> or <kbd>🔴 High</kbd>.

> [!IMPORTANT]
> **The numbers are always yours.** Litres, norms and statuses are computed **locally and
> deterministically**. Groq AI is *optional* — it can tidy up the paste, match unknown routes
> and explain results, but it can **never** change a number or a status.

---

## ✨ Features

<table>
<tr>
<td width="50%" valign="top">

### 🧭 Three-step flow
**Paste → Clarify → Analyze**, with a visible step indicator. Clarify is optional — known routes analyze fully offline.

### 🧹 AI message cleanup
Groq returns a clean, **editable** pattern before analysis. The raw paste is kept in History.

### 📐 Deterministic norm analysis
Routes, aliases, back loads, waiting time and tolerance — all applied locally. Each driver gets a norm range, actual litres, difference (L and %) and a status flag.

### 🤖 AI explanations, safely
After calculation, Groq may explain *why* a driver is flagged. Strict JSON is validated; any mismatch, timeout or bad response falls back silently to the local result.

</td>
<td width="50%" valign="top">

### 🗺️ Destination manager
Add, edit, duplicate, enable/disable, delete and search routes — or import/export CSV. Validation catches bad numbers and duplicate names/aliases.

### 📈 Trend prediction
Risk-sorted **"likely high consumers"** from saved days, with sparklines, average difference, High-day count and slope.

### 🗂️ History
Open, compare two days, re-analyze with the current scale, or delete saved days.

### 📤 Exports
Excel, CSV and both charts as PNG. **No API key is ever exported.**

### 🎨 Modern UI
Summary cards, sortable/filterable table, driver details, inline errors with retry, toasts, empty states, **light/dark theme**, remembered window size and keyboard shortcuts.

</td>
</tr>
</table>

---

## 🚀 Quick start

### ▶️ Run from source

```bat
python -m pip install -r requirements.txt
python app.py
```

> Requires **Python 3.10+** and the packages in [`requirements.txt`](requirements.txt).

### 📦 Build a single `.exe`

```bat
build.bat
```

✅ Output: `dist\Driver Diesel Analyzer.exe` — windowed, no console.
The build uses `Driver Diesel Analyzer.spec`, bundles the icon assets and matplotlib data,
and the packaged app applies additive database migrations on first launch.

---

## 🔄 How it works

```mermaid
flowchart LR
    A["📋 Paste<br/>WhatsApp message"] --> B{"✨ Clarify<br/>with Groq?"}
    B -- "optional" --> C["📝 Clean, editable<br/>pattern"]
    B -- "skip" --> D
    C --> D["⚙️ Local parser<br/>+ calculator"]
    D --> E["📊 Results, charts<br/>& statuses"]
    E --> F["💾 Saved to History"]
    E -. "optional" .-> G["🤖 AI explanation"]
```

<details open>
<summary><b>1️⃣ Paste</b></summary>

<br/>

Paste the raw WhatsApp diesel message and choose the saved day.
Press <kbd>Ctrl</kbd> + <kbd>Enter</kbd> to analyze from the Paste or Clarify step.

</details>

<details open>
<summary><b>2️⃣ Clarify with AI <i>(optional)</i></b></summary>

<br/>

**Clarify with Groq AI** sends the paste to Groq and shows a clean, editable pattern:

```text
Khurram Shahzad 430 liter
Al Ain Coca-Cola to DIP Techno Park
Back Load can pack to Al Ain
Al Ain Coca-Cola to DIP
Back Load crown to Al Ain
```

Edit any line if needed — **Analyze** uses exactly this text.

</details>

<details open>
<summary><b>3️⃣ Analyze</b></summary>

<br/>

The local parser and calculator run first. You get:

| | Item | What it shows |
| :-: | --- | --- |
| 🧾 | **Summary cards** | Total actual, total norm, difference, High count, highest consumer |
| 📋 | **Results table** | Driver, trips, norm range, actual, difference (L and %), status, notes |
| 🚦 | **Status badge** | 🟢 Normal · 🟡 Watch · 🔴 High — colour plus text/icon |
| 👤 | **Selected driver** | Norm range, limits, warnings and top contributing trips |
| 🤖 | **AI insight** | Optional plain-language explanation, clearly labelled *AI-generated* |
| 📈 | **Trend watch** | Risk-sorted drivers from saved days |
| 📊 | **Charts** | Actual vs norm, and difference from norm (highest first) |

Every analysis is saved to History automatically. A later manual route fix updates
that saved day instead of creating a duplicate.

</details>

---

## 🧩 Route matching

Matching is **deterministic** and runs in this order:

| Step | Method | Notes |
| :-: | --- | --- |
| **1** | 🎯 Exact destination name | |
| **2** | 🏷️ Exact alias | |
| **3** | 🔍 Fuzzy match | `difflib`, cutoff `0.8`; substring containment is a strong hint |
| **4** | 🤖 Groq fallback | Only for still-unknown lines, and only if a key is set |
| **5** | ✍️ Manual fix | |

> [!TIP]
> Groq route answers are **cached in SQLite**, so the same line is never sent twice.
> Unmatched lines appear in the results banner — **Fix routes** lets you pick a route,
> save the text as an alias, or add a new route with its own norm.

---

## 🚦 Status rules

| Status | Condition |
| :-: | --- |
| 🟢 **Normal** | Actual is below the Watch band |
| 🟡 **Watch** | Actual is within the configured margin below the High limit — including exactly at the High limit and exactly at the Watch limit |
| 🔴 **High** | Actual is strictly above `norm × (1 + tolerance%)` |

- ⚙️ Tolerance and the Watch margin are editable in **Settings**.
- 📏 For a norm range, the **maximum** is used for the High limit.
- 🔁 Destination-specific back-load norms override the global back-load range.
- ⏱️ Waiting adds `allowance × wait hours ÷ hours-per-allowance` to the trip norm.

---

## 🗺️ Destination manager

<sub>Settings ▸ Destinations</sub>

| Field | Example |
| --- | --- |
| Route name | `Al Ain Coca-Cola to DIP` |
| Norm litres | `95` |
| Back-load norm | `60` *(blank uses the global range)* |
| Aliases | `DIP`, `DIP Techno Park` |
| Active | on / off |

- 🔎 Search matches names **and** aliases.
- 📑 **Duplicate** copies a destination under a new name (aliases left blank to avoid conflicts).
- 📥 **CSV import** accepts `name`/`route` and `norm_litres`/`norm` headers, plus optional
  `back_load_norm_litres`, `aliases` and `active`. Export writes the same columns.

> [!NOTE]
> Changing a destination affects the **next** Analyze. Saved days keep their original
> results until you choose **Re-analyze** in History.

---

## 📈 Trend prediction

Trends use distinct **saved days**, not calendar days — the last **N** saved days
(default `14`), with at least **M** required (default `3`). For each driver:

- 📉 average difference from norm
- 🔴 number of High days in the window
- ↗️ linear slope of the difference
- 🎯 **risk score** = `average + 10 × High days + upward slope`

Drivers are sorted by risk, each with a sparkline and a plain label such as
*"High on 4 of last 10 saved days, trending up"*. An optional AI summary is labelled
**AI-generated** and only summarizes the already-computed statistics.

---

## 🔑 Groq API key

Set your own key in **Settings**, or leave it blank and use environment variables:

| Variable | Purpose | Default |
| --- | --- | --- |
| `GROQ_API_KEY` | Your Groq API key | — |
| `GROQ_MODEL` | Model to use | `openai/gpt-oss-120b` |

- 🔒 Stored **only** in your local SQLite database — never in source, logs or exports.
- 🙈 The key field is never pre-filled; leave it blank to keep the current key.
- 🧽 A key that older builds embedded is removed from the live database and migration
  backups by SHA-256 match, without storing the key in source.
- 🔁 Groq calls use timeouts and retries with backoff; failures show inline with **Retry**.

> [!WARNING]
> **If a key was ever shared or committed, rotate it in the Groq console.**

---

## 💾 Data location & migrations

```text
%APPDATA%\DriverDieselAnalyzer\diesel_analyzer.db
```

Stores destinations, aliases, settings, the AI route cache, saved days and the API key.

- 🧱 Schema upgrades are **additive**, tracked in `schema_version`.
- 🛟 Before the first migration, a timestamped backup is written next to the database:
  `diesel_analyzer.backup-v<version>-<timestamp>.db`
- ✅ Existing norms and history are copied — **never dropped or rewritten** automatically.

---

## 🧪 Tests

Run everything at once:

```bat
python run_tests.py
```

<details>
<summary>Or run test files individually</summary>

```bat
python test_parser.py
python test_analysis.py
python test_destinations.py
python test_db.py
python test_groq.py
python test_ui_smoke.py
```

</details>

> `test_ui_smoke.py` uses Qt's offscreen platform and a temporary database —
> it never touches real data or calls Groq.

---

## 🗂️ Project layout

```text
📁 DieselCalc
├── 🚀 app.py               entry point, --smoke-test, icon and Qt setup
├── 🧬 models.py            dataclasses shared by all layers
├── 📝 parser.py            rule-based WhatsApp parsing
├── 🔤 textutils.py         normalisation, back-load / wait detection
├── 📐 analysis.py          norm comparison, status rules, overage attribution, trends
├── 🗺️ destinations.py      destination CRUD, validation, CSV, matching
├── 🤖 groq_client.py       Groq HTTP, retries, strict JSON, clarify / route / explain
├── 🔄 pipeline.py          parse → optional route fallback → calculate
├── 💾 db.py                SQLite, additive migrations, backups, history
├── 📤 export.py            Excel / CSV / chart export
├── 📍 paths.py             AppData database path and bundled-resource lookup
├── 🧩 core.py              compatibility facade for older imports
├── 🎨 ui/                  PySide6 screens, widgets, theme, charts and workers
├── 🖼️ assets/              app icons
├── 🧪 test_*.py            automated tests
├── ▶️ run_tests.py         runs every test file
├── 🛠️ build.bat            PyInstaller build
└── 📦 Driver Diesel Analyzer.spec
```

---

## 🩺 Troubleshooting

<details>
<summary><b>⚠️ Groq errors or timeouts</b></summary>
<br/>
The inline banner shows the reason and a <b>Retry</b> button. Known routes still analyze offline; unknown lines remain manual.
</details>

<details>
<summary><b>❓ A route is never matched</b></summary>
<br/>
Add it, with aliases, under <b>Settings ▸ Destinations</b>, or use <b>Fix routes</b> after analysis.
</details>

<details>
<summary><b>🔢 Numbers look wrong</b></summary>
<br/>
Check tolerance, Watch margin, back-load range, waiting settings and the destination norm. Re-analyze a saved day after changing them.
</details>

<details>
<summary><b>📉 Trends say "not enough data"</b></summary>
<br/>
Save at least the configured minimum number of distinct days (default 3), or lower the minimum in Settings.
</details>

<details>
<summary><b>🛑 The app does not start</b></summary>
<br/>
Run <code>python app.py</code> from a terminal to see the readable startup error. The packaged build is windowed, so it shows a message box instead of a console.
</details>

---

<div align="center">

**Built with** 🐍 Python · 🖼️ PySide6 · 📊 matplotlib · 🐼 pandas · ⚡ Groq

<sub>Made for fleet teams who'd rather read insights than spreadsheets. ⛽</sub>

</div>
