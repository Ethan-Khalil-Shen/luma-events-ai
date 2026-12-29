---
name: Luma Events AI
description: >-
  Use when building a daily or weekly digest of AI (or other topic) events in a
  city from Luma: collect, enrich, add transit times (London only), rank picks for the user,
  show cards and collect feedback. It does not sign in, register for events or pay.
---
# Luma Events AI: city events digest

Goal: turn Luma's public event listings for one city and topic into a short, ranked, readable digest the user can pick from. It only reads public information: it does not sign in, register for events or pay, and it needs no paid API key.

## 1. Collect (public JSON API, no key)
- City list: `curl -s "https://api.luma.com/discover/get-paginated-events?slug=<city>&pagination_limit=20"` (place slugs: london, sf, nyc, berlin, ...).
- Topic near the city: `curl -s "https://api.luma.com/discover/get-paginated-events?slug=<topic>&latitude=<lat>&longitude=<lon>&pagination_limit=20"`. A category slug needs lat/lon, or the result comes back empty.
- Page while `has_more` is true, using `pagination_cursor=<next_cursor>`. The response is `{entries:[{event, hosts, calendar, ticket_info, guest_count}], has_more, next_cursor}`.
- Merge and dedupe by `event.api_id`. Keep the city and time window (e.g. the next 14 days, in the city's timezone). Topic rule: from the topic category, OR keywords in the name, calendar or hosts. Record which rule matched.
- Slugs and coordinates: the `__NEXT_DATA__` script on https://luma.com/discover, at `props.pageProps.initialData`.
- Another city: use its place slug (the last part of its page, e.g. `luma.com/sf`; `san-francisco` is not a place), coordinates, timezone, area box and city names. In this repository these are `region` and `sources` in `config.jsonc`, see README, "Changing the region". Fetch the new city's list before reusing anything saved for the old one.
- There's no public free-text search (`/search/get-results` returns 401). Use `api.luma.com`, not `api.lu.ma`.

## 2. Event detail
`curl -s "https://api.luma.com/url?url=<event.url>"` returns `{kind:'event', data:{...}}`, with 404 for an unknown slug. From it read:
- The description text: `description_mirror` content[].content[].text.
- `registration_questions[]` (label, required), and `phone_number_requirement`.
- `geo_address_visibility`: when it's `guests-only`, the address is hidden until you register, so show the area only.
- Registration state, first match: sold_out (add waitlist if `waitlist_active`); unlock_code_required (`show_unlock_code_option`); paid (any `ticket_types[].cents` > 0 or `is_free` false); else open_free. Add approval_required when `require_approval` is set.
- `guest_count` is often 0 for hosts who hide it, so show it as 「未公开」, not 0.

## 3. Enrich (never invent; write 未注明)
- A summary in the user's language plus the agenda; speakers with title, company and background (from the description first, then a light web lookup, marked as such; don't guess between namesakes); hosts and sponsors; food; format; audience; the registration questions.
- Competitions (hackathon, challenge, prize, bounty, pitch): content, theme or tracks, prizes, cash, perks, exactly as stated.
- Transit, in London only (elsewhere no travel time is looked up, estimated or shown, and no event is excluded for it): the free TfL Journey Planner API `https://api.tfl.gov.uk/Journey/JourneyResults/<from postcode>/to/<postcode or lat,lon>?date=yyyyMMdd&time=HHmm&timeIs=Arriving`. Take the fastest journey's duration and lines. For hidden venues, route to the area centre and mark it approximate. Throttle the calls.
- Cache by api_id across runs: reuse the enrichment and refresh only the state and counts.

## 4. Rank for the user
- Score each event ★1–5 against the user's stated goals, plus logistics (travel limit, time windows). Label it as the assistant's judgement.
- Exclude events the user can't attend (restricted audience, invite-only, sold out with no waitlist, paid or unlock-code, over the travel limit in London) and note why.
- Pick the top N with no time overlap. List strong clashing events as same-slot alternatives. Then about 10 more 'also worth a look', and everything else collapsed.
- Apply past feedback: lean towards events like the liked ones, and never re-pick a disliked one.

## 5. Present
A Page with the user's preferences line, top-N pick cards with reasons, collapsed sections, day-grouped cards (title in both languages, time, ★, state and format badges, area, transit (London only), food, speakers, one-line reason, expandable details), filters and sorting, and per-card checkbox plus 想去 / 不感兴趣 buttons with copy buttons. No sign-up or personal-data fields. Mark events new by checking a seen-ids file.

## 6. Feedback
- Collect the user's 想去 / 不感兴趣 feedback and apply it to the next digest.
- Registration is left to the user on the event's own Luma page. Never sign in, RSVP, register or pay on the user's behalf.
