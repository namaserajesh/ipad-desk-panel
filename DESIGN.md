# Desk Panel design system

Direction **B, Home Screen widgets**, chosen by Rajesh Namase on 2026-12-02 from three mockups (A StandBy, B
Home Screen widgets, C Lock Screen glance). The approved mockup is the spec; this file turns it into rules.

## Surface

| | |
|---|---|
| Device | iPad Mini 2, iOS 12.5.7, Safari 12, 1024 x 768 pt landscape, home-screen web app, always on, on a charger |
| Viewing | Glanced at from arm's length; read in under two seconds |
| Mode | Read-only dashboard. Touch only for timers and settings |
| Browser limits | ES5 only; comma `hsl()`; no flex `gap`, `clamp()`, `:is()`, `inset`, `aspect-ratio`, `:focus-visible`, `dvh` |

## Personality

iOS Home Screen widgets on a black wall: quiet tiles, one hue per widget, big numbers, nothing decorative.
Every tile answers one question (what time, what weather, how much Claude, who needs me, what am I tracking,
is the Mac all right).

## Board

4 columns x 3 rows, padding 32, gap 24 (tile 222 x 219 at 1024 x 768).

```
clock    clock    weather  usage
sessions sessions clockify clockify
sessions sessions mac      mac
```

Portrait (768 wide): two columns, clock and wide tiles span both, the sessions list grows and the page is the
only scroll. Under 600 wide (phone, iPad Split View, Safari zoom): one column, page scrolls, Clockify's Today and
month sit side by side under the timer, Mac rings 72 px. Phone landscape: two columns, page scrolls.

## Color

Three layers in `panel.css`: primitives, semantic roles, component tokens. Widgets take a hue role each:

| Widget | Hue role | Dark | Light (text-safe) |
|---|---|---|---|
| Claude usage, Claude Code | `--hue-claude` | `#ff9f0a` | `hsl(28, 100%, 30%)` |
| Weekly ring | `--hue-claude-2` | `#ffd60a` | `hsl(40, 100%, 33%)` |
| Clockify | `--hue-clockify` | `#64d2ff` | `hsl(200, 100%, 33%)` |
| Mac | `--hue-mac` | `#30d158` | `hsl(135, 60%, 30%)` |
| Working | `--hue-working` | `#0a84ff` | `hsl(211, 100%, 42%)` |
| Bad (disk full, error, running dot) | `--color-bad` | `#ff453a` | `hsl(4, 75%, 45%)` |

Every fill that carries text has a paired role, so no theme puts a light glyph on a light fill:
`--color-accent-fill` with `--color-on-accent` (dark `hsl(211, 100%, 45%)`, white on it 4.76:1),
`--color-on-status` for glyphs on orange or green dots (black in dark and Dim, near-black in Red),
`--color-accent-text` and `--color-bad-text` for text, separate from the fills. Each night style sets all of them.

Tracks use the same hue at 22 % alpha. Weather is the one tile with its own fill: a sky gradient by condition
(day clear, day grey, night), white text, top stop dark enough for 4.5:1.

AQI uses India's NAQI bands, shown as a dot only (the words carry the meaning): Good `#30d158`, Satisfactory
`hsl(90, 60%, 55%)`, Moderate `#ffd60a`, Poor `#ff9f0a`, Very poor `#ff453a`, Severe `hsl(345, 70%, 45%)`.

The weather glyph is multicolor, as on iOS: yellow sun and lightning (`--wx-sun`), pale moon (`--wx-moon`), white
clouds, fog and snow (`--wx-cloud`), blue rain (`--wx-rain`). Dim lowers them all, Red turns them red. On the plain
tile the clouds fall back to the text color.

Night (22:00 to 07:00): Dim (the default) lowers every role and keeps each widget's hue; Red, only when picked in
Settings, turns every role red on near-black. Night never changes layout.

## Type

System font (SF on the iPad). Numbers use tabular figures.

| Role | Size / weight |
|---|---|
| Clock | 96 / 600, AM-PM 26 / 600 secondary |
| Calendar day | 72 / 300; weekday 14 / 700 caps in red; month 15 / 500 |
| Temperature | 58 / 300 |
| Clockify elapsed | 64 / 300 |
| Stat value | 28 / 600 |
| Ring legend value | 28 / 700 in the ring's hue |
| Row title | 17 / 600 |
| Body, row subtitle | 15 / 400 |
| Widget title | 15 / 600 in the widget's hue |
| Meta, labels | 13 / 500 to 600 secondary |

## Space, radius, motion

Spacing steps 4, 8, 12, 16, 24, 32; tile header to content is always 12 (`--tile-head-gap`). Tile radius 26,
padding 16 x 18. Sheet radius 26. Inner radius 12. Shadows: sheet `0 20 60` at 35 %, segmented thumb `0 1 4` at
20 %; tiles have none. Layers: banner 20, sheet 30.
Touch targets at least 44 x 44. Motion: press 100 ms ease-out opacity; sheets open in 200 ms, close in 150 ms,
banner 200 ms fade; data never
animates on refresh. Reduced motion keeps fades only.

## Components

| Component | Rule |
|---|---|
| Tile | `--tile-bg`, radius 26, header row 20 tall: 16 px glyph + title in hue (left), meta 13 secondary (right) |
| Ring (usage) | One account: weekly ring r 42, stroke 14, round caps, legend beside |
| Bars (usage) | Two or more accounts: one row per window, "Account · 5-hour" 14 / 600 and % 15 / 700, bar and % in traffic-light color (good under 75 %, warning from 75 %, bad from 90 %), 6 px bar on a track of the same color at track alpha, time left 12 / 500 secondary |
| Ring (Mac) | 88 px, stroke 8, glyph centred, value 17 / 600 and label 13 below; hue turns warning then bad by threshold |
| Session row | Subtitle starts with the account when two accounts are open ("TechLila · Working · 7 min"). 40 px filled circle with a state glyph (working three dots blue, needs you ! orange, done tick green, error cross red, ready ring grey, no signal dashed grey), title, subtitle "State · 7 min", inset separator |
| Clock tile | Whole left side opens Timers; a pill under the time shows a running timer; settings glyph bottom right |
| Sheet | Centred card, radius 26, dim backdrop, Escape and backdrop close it, focus stays inside |
| Banner | Small capsule in the top padding strip, never over a tile, never takes taps |

## States (every data tile)

| State | Shows |
|---|---|
| Loading | Title and tracks only; sessions get three skeleton rows |
| Waiting (Mac never answered) | Every tile says "Waiting for the Mac"; no setup hints before the first answer |
| Empty | One sentence and what makes it fill |
| Live | Data |
| Stale (Mac unreachable) | Values stay readable, marks dim to 40 %, ages keep counting, banner says since when; Night Red dims the whole board |
| Old data (Mac up, source late) | Clockify "Updated N ago" after 3 min; AQI shows its age after 1 h, hides after 6 h; weather appends its age |
| Unavailable | Plain words: "Weather unavailable", "Mac stats unavailable", "Clockify didn't accept the key" |
| Not set up | Clockify without a key: how to add it |

Connection lives in one place, `body[data-conn]`: `loading`, `live`, `offline`, `error`, `auth`. Each tile also
carries `data-state`. A rejected panel key keeps retrying and the banner points to Settings › Change panel key.

## Content

Sentence case. Buttons are verbs. No exclamation marks, no emoji, no trailing periods on labels. Durations
"2 h 10 m" in stats and "7 min" in rows. Times follow the 12 or 24 h setting.

## Decision log

- 2026-12-02: Read-only panel; Allow/Deny dropped (Rajesh Namase, 2026-12-02).
- 2026-12-02: v1 and v2 rejected as not Apple-level; three directions mocked; B chosen (Rajesh Namase, 2026-12-02).
- 2026-12-02: AQI from Google Air Quality, India NAQI first (Rajesh Namase, 2026-12-02: "Similar to Android, show AQI").
- 2026-12-02: Clockify tile: month hours, today hours, running timer (Rajesh Namase, 2026-12-02).
- 2026-12-02: Timers move into a sheet opened from the clock tile, since B has no timer tile (inferred from the B layout).
- 2026-12-02: Always-on use: Auto-Lock Never, Guided Access optional (Rajesh Namase, 2026-12-02, set up).
- 2026-12-02: Claude tile shows the weekly limit only; the 5-hour ring dropped (Rajesh Namase, 2026-12-02: no 5-hour limit on his plan).
- 2026-12-02: Reset shown as time left, "3 days / 5 hours left", not "Sat 6:30 PM" (Rajesh Namase, 2026-12-02).
- 2026-12-02: The clock scales down to fit its half of the tile; Safari 12 drew "PM" into the calendar divider (Rajesh Namase, 2026-12-02, seen on the iPad).
- 2026-12-02: The page reloads itself when the page files on the Mac change; a home-screen web app never reloads on its own (inferred after the iPad kept v2).
- 2026-12-02: Five-group design review (20 checks); every finding fixed after a before/after page (Rajesh Namase, 2026-12-02: "Fix all").
- 2026-12-02: Narrow layouts (phone, Split View, phone landscape, portrait) as shown on the before/after page (Rajesh Namase, 2026-12-02, approved).
- 2026-12-02: Weather glyph is the yellow sun from the B mockup, white outline kept as a Design option (Rajesh Namase, 2026-12-02).
- 2026-12-02: Weather tile ports the phone widget's rule: UV by day, high and low after sunset, next sunset or sunrise, rain chance from 20% (Rajesh Namase, 2026-12-02: "Similar to the S23 phone, add more things like UV, Sunset Sunrise").
- 2026-12-02: Sessions and usage from both Claude accounts on this Mac; the TechLila account shows its 5-hour and weekly limits (Rajesh Namase, 2026-12-02).
- 2026-12-02: Usage bars use traffic-light colors, green, amber and red by the usage thresholds, not the Claude hue (Rajesh Namase, 2026-12-02: "can we use proper green/red bars there?").
- 2026-12-02: Weather lines read condition, then sunset or sunrise, then UV (or high/low at night), then AQI (Rajesh Namase, 2026-12-02: "show Sunset then UV then AQI").
- 2026-12-02: Weather icons in color for every condition, clouds and rain included (Rajesh Namase, 2026-12-02: "Show the weather icon in color for clouds too").
- 2026-12-02: Night style defaults to Dim; Night Red stays in Settings but is never the default (Rajesh Namase, 2026-12-02: "I don't want to use Night red for widgets").
- 2026-12-02: A session waiting for you chimes once and outlines the Sessions tile in the warning color; working rows name the last tool (Rajesh Namase, 2026-12-02).
- 2026-12-02: Rain line uses the next 12 hours (first hour at 40% or more) instead of the day's chance (Rajesh Namase, 2026-12-02).
- 2026-12-02: Clockify shows a monthly hour goal with pace against the share of the month gone; the goal's projects live in the local config only (Rajesh Namase, 2026-12-02).
