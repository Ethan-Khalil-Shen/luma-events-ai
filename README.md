# Luma London AI

<p align="center"><em>A daily digest of AI events in London listed on Luma.</em></p>

<p align="center">
  <img alt="Platform: macOS" src="https://img.shields.io/badge/macOS-python3-black">
  <img alt="Language: Python" src="https://img.shields.io/badge/Python-3.9%2B-blue">
  <img alt="License: MIT" src="https://img.shields.io/badge/License-MIT-green">
</p>

> Screenshots coming soon — the generated digest page with the evening's picks.

**Luma London AI** (`luma_digest`) runs on a Mac and, every evening, collects AI events in London from [Luma](https://luma.com) for the next two weeks. It filters and scores them against the preferences in `config.jsonc`, selects the evening's picks, and writes a local web page plus a standard JSON file.

It only reads public information: it does not sign in, register for events or pay, and it needs no paid API key.

## Features

- **Collection.** Reads Luma's public listing endpoints for the London city page and the AI category near London, follows pagination, removes duplicates by event ID, and keeps events in Greater London that start within the configured time window (14 days by default). Online-only events are left out by default.
- **Event details.** Reads each event's public detail page data: description, registration questions, ticket types and whether the address is hidden until registration.
- **Travel time.** Uses the free TfL Journey Planner API to find the fastest public-transport journey from the configured starting postcode, arriving by the event start. Hidden venues are estimated from the area centre and marked as approximate. If TfL refuses anonymous requests, the program retries and can ask Claude for an estimate (shown as an AI estimate).
- **Scoring and picks.** Scores events against configurable goals (for example meeting founders, hands-on AI technical content, and hackathons with prizes) and applies exclusion rules such as paid events, events requiring an unlock code, sold-out events, invite-only events and events over the travel limit. It selects a configurable number of picks (5 by default) with no time overlap, lists same-slot alternatives, and adds an "also worth a look" section.
- **Feedback.** Feedback copied from the page ("want to go" / "not interested") can be imported with `luma feedback`; later rankings take it into account, and disliked events are not picked again.
- **Optional AI fill-in.** After each online run, the program can ask the locally installed Claude Code command line (`claude -p`), signed in with your own Claude account, to write missing Chinese descriptions, star ratings and recommendation reasons. This uses your Claude plan's quota and can be turned off with `"enabled": false` in the `ai` section, or skipped for one run with `luma run --no-ai`.
- **Output.** `digest.html` (local page), `digest.json` (standard JSON, schema `luma-digest/1`), `needs_enrichment.json`, `page-data.json` and, via `luma page-tsx`, a card page built from the included template.
- **Daily schedule.** `install.sh` installs a macOS LaunchAgent that tries to run from 17:50, with hourly retries from 18:30 to 22:30; after one successful run that day, later slots are skipped. A macOS notification reports the result.

## Requirements

- macOS (the installer and daily schedule use macOS features)
- Python 3.9 or later (`/usr/bin/python3`, available after `xcode-select --install`)
- Optional: Claude Code, signed in, for the automatic AI fill-in

## Installation

```bash
git clone https://github.com/Ethan-Khalil-Shen/luma-london-ai.git
cd luma-london-ai
bash install.sh
```

`install.sh` runs the bundled tests first, copies the program to `~/Library/Application Support/LumaLondonAI/app`, creates `config.jsonc` there from `config.example.jsonc` on first install, adds the `luma` command-line entry point and enables the daily LaunchAgent. It never deletes anything: replaced files are moved to `backup/`.

To edit preferences, change `~/Library/Application Support/LumaLondonAI/config.jsonc`, including the starting postcode (`travel.tfl_from`), the travel limit (`travel.max_minutes`), goals and exclusion rules. The example configuration uses generic defaults: a Central London starting point (`SW1A 1AA`), no student status (`audience.is_student: false`) and no school (`audience.schools: []`).

To stop the daily schedule: `bash uninstall.sh`.

## Common commands

| Command | What it does |
|---|---|
| `luma run` | Fetch online and generate the results now |
| `luma run --offline` | Regenerate from the cache without going online (does not call Claude) |
| `luma run --no-ai` | Fetch online, but skip the Claude fill-in this time |
| `luma open` | Open the latest page |
| `luma status` | Last run, the last 7 days, schedule status, AI fill-in availability |
| `pbpaste \| luma feedback` | Import feedback copied from the page |
| `luma nightly --force` | Trigger the daily task manually |

The Chinese guide [`使用说明.md`](使用说明.md) describes installation, preferences, the AI step, the page, file locations, rules, tests and known limitations in detail.

## Tests

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -t .
```

## License

[MIT](LICENSE) © 2026 Ethan Khalil Shen

Website: [ethankshen.com](https://ethankshen.com)
