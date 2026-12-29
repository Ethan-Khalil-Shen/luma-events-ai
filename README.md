# Luma Events AI

<p align="center"><em>A daily digest of AI events in your city listed on Luma. London by default.</em></p>

<p align="center">
  <img alt="Platform: macOS" src="https://img.shields.io/badge/macOS-python3-black">
  <img alt="Language: Python" src="https://img.shields.io/badge/Python-3.9%2B-blue">
  <img alt="License: MIT" src="https://img.shields.io/badge/License-MIT-green">
</p>

> Screenshots coming soon — the generated digest page with the evening's picks.

**Luma Events AI** (`luma_digest`) runs on a Mac and, every evening, collects AI events in one city from [Luma](https://luma.com) for the next two weeks. The city is London unless you [change the region](#changing-the-region). It filters and scores them against the preferences in `config.jsonc`, selects the evening's picks, and writes a local web page plus a standard JSON file.

It only reads public information: it does not sign in, register for events or pay, and it needs no paid API key.

## Features

- **Collection.** Reads Luma's public listing endpoints for the city page and the AI category near that city, follows pagination, removes duplicates by event ID, and keeps events in the configured area (Greater London by default) that start within the configured time window (14 days by default). Online-only events are left out by default.
- **Event details.** Reads each event's public detail page data: description, registration questions, ticket types and whether the address is hidden until registration.
- **Travel time (London only).** Uses the free TfL Journey Planner API to find the fastest public-transport journey from the configured starting postcode, arriving by the event start. Hidden venues are estimated from the area centre and marked as approximate. If TfL refuses anonymous requests, the program retries and can ask Claude for an estimate (shown as an AI estimate). In any other region no travel time is looked up, estimated or shown, and the travel limit does not apply.
- **Scoring and picks.** Scores events against configurable goals (for example meeting founders, hands-on AI technical content, and hackathons with prizes) and applies exclusion rules such as paid events, events requiring an unlock code, sold-out events, invite-only events and events over the travel limit. It selects a configurable number of picks (5 by default) with no time overlap, lists same-slot alternatives, and adds an "also worth a look" section.
- **Feedback.** Feedback copied from the page ("want to go" / "not interested") can be imported with `luma feedback`; later rankings take it into account, and disliked events are not picked again.
- **Optional AI fill-in.** After each online run, the program can ask the locally installed Claude Code command line (`claude -p`), signed in with your own Claude account, to write missing Chinese descriptions, star ratings and recommendation reasons. This uses your Claude plan's quota and can be turned off with `"enabled": false` in the `ai` section, or skipped for one run with `luma run --no-ai`.
- **Output.** `digest.html` (local page), `digest.json` (standard JSON, schema `luma-digest/1`), `needs_enrichment.json`, `page-data.json` and, via `luma page-tsx`, a card page built from the included template.
- **Daily schedule.** `install.sh` installs a macOS LaunchAgent that tries to run from 17:50 (the Mac's local time), with hourly retries from 18:30 to 22:30; after one successful run that day, later slots are skipped. A slot before `schedule.run_after` (17:45) is skipped too: that is London time for London, and the Mac's local time for any other region. With the region set to London, a Mac in a distant time zone may therefore skip every slot. A macOS notification reports the result.

## Requirements

- macOS (the installer and daily schedule use macOS features)
- Python 3.9 or later (`/usr/bin/python3`, available after `xcode-select --install`)
- Optional: Claude Code, signed in, for the automatic AI fill-in

## Installation

```bash
git clone https://github.com/Ethan-Khalil-Shen/luma-events-ai.git
cd luma-events-ai
bash install.sh
```

`install.sh` runs the bundled tests first, copies the program to `~/Library/Application Support/LumaLondonAI/app`, creates `config.jsonc` there from `config.example.jsonc` on first install, adds the `luma` command-line entry point and enables the daily LaunchAgent. It never deletes anything: replaced files are moved to `backup/`.

To edit preferences, change `~/Library/Application Support/LumaLondonAI/config.jsonc`, including the starting postcode (`travel.tfl_from`), the travel limit (`travel.max_minutes`), goals and exclusion rules. The example configuration uses generic defaults: a Central London starting point (`SW1A 1AA`), no student status (`audience.is_student: false`) and no school (`audience.schools: []`).

To stop the daily schedule: `bash uninstall.sh`.

## Changing the region

Edit two sections of `config.jsonc`: `region`, and the city settings in `sources` (keep the other `sources` settings as they are). For San Francisco:

```jsonc
  "region": {
    "display_name_zh": "旧金山",
    "city_names": ["san francisco"],
    "country_code": "US"
  },
  "sources": {
    "city_slug": "sf",
    "center": {"lat": 37.7749, "lon": -122.4194},
    "timezone": "America/Los_Angeles",
    "area_bbox": {"south": 37.70, "north": 37.84, "west": -122.53, "east": -122.35},
    "area_name_zh": "旧金山"
  },
```

- `sources.city_slug` is the last part of the city's page on Luma, here [luma.com/sf](https://luma.com/sf). `san-francisco` is not a place Luma knows. This setting alone decides whether the region is London.
- `sources.center`, `timezone`, `area_bbox` and `area_name_zh` are the point used to find AI events nearby, the time zone for all dates and times, the latitude/longitude box events must lie in, and the area's name in venue lines. The box above covers the city of San Francisco; widen it to include Oakland or the rest of the Bay Area.
- `region.display_name_zh` is the name in the page title, notifications and the prompt for Claude. Without it, `sources.area_name_zh` is used.
- `region.city_names` and `country_code` are only used for events without coordinates. Without `city_names` such events are left out, and the page says how many. Set `country_code` as well: without it, or with `null`, a city of the same name in another country counts too (there is a Manchester in the UK and in the US).
- What you write in `region` is used as written. Only London falls back to London's values for what you leave out.

Then run `luma status`, which lists city settings that still have London's value, and `luma run` once. Do not start with `luma run --offline`: it reuses the list fetched for the previous city, and warns about it.

## Common commands

| Command | What it does |
|---|---|
| `luma run` | Fetch online and generate the results now |
| `luma run --offline` | Regenerate from the cache without going online (does not call Claude; after changing the region, run `luma run` first) |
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
