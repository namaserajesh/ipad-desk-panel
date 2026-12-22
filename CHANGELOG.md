# Changelog

All notable changes to this project are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [0.3.0] - 2026-12-22

### Added
- `trusted_ips`: listed LAN addresses (the iPad) get the data without the panel key, and the page no longer opens
  the key sheet before asking the Mac, so a re-added home-screen icon works with no typing.
- Offline copy for the iPad: the page lists its files in `/panel.appcache`, so the home-screen app opens from its own
  copy while the Mac is off and retries, instead of a white screen that only a force-quit cleared. New page files reach
  the iPad through the cache's update check, then the page reloads once.
- Due on GitHub: with `github_due` on, the Sessions tile lists open issues titled `(due YYYY-MM-DD)` that fall due
  within a week, soonest first: two rows show and the rest scroll, with a count of rows below; late in red, today in
  orange. Design mode has a sample.
- A chime and an orange outline on the Sessions tile when a session starts waiting for you; Settings can turn the
  sound off, and the tile says when the iPad needs a tap before it may play sound.
- Working rows name the last tool used ("Working · Bash · 3 min").
- Rain from the next 12 hours: "Rain ~5 PM" when an hour has a 40% chance or better.
- Monthly Clockify hour goals by project (`clockify_goals`), with progress and pace ("1 h 10 min behind").
- Under the goal, today on its projects against its daily share ("3 h 0 m of 4 h 33 m today"), green once met; the
  goal pace stays in hours past a day ("35 h 27 min ahead", not "1 d 11 h").
- Usage bars warn when a window will run out before it resets at the rate so far ("Full by Sat 2:07 AM").
- The last good Clockify figures are kept on disk (mode 600), so a helper restart shows them with their age
  instead of an empty tile until the next fetch works.
- A goal's optional `working_days` (e.g. 22) paces it by weekdays: goal ÷ working days for each Monday-to-Friday
  day already over, so nights and weekends no longer count against it.
- `clockify_paused_until` (a local time) stops Clockify calls until then, so another script using the same key gets
  the hourly cap; the cached figures stay on screen, and fetching resumes on its own once the time passes.

### Changed
- Mac tile: memory shows memory pressure (Normal, High, Critical, colored by the kernel's pressure level) instead of
  GB used, which always looks nearly full because macOS fills spare RAM with cache.
- The "Can't reach the Mac" line names the address it is trying, so a changed Mac address shows at a glance.
- Landscape layout: Clockify and Mac now sit on the left and the Claude Code sessions list on the right, under the
  Claude usage tile, so both Claude tiles share one side. Reading and focus order follow (sessions last).
- Clockify is fetched 10 times an hour (every 6 minutes), leaving room for other scripts on the same API key.
- Weather icons are multicolor for every condition: white clouds, yellow sun and lightning, blue rain.
- Night style defaults to Dim, which keeps each widget's colors; Red is still in Settings.
- Usage bars are green, amber from 75% and red from 90%, so a limit near its end reads at a glance.

### Fixed
- The helper exits on its own once Homebrew deletes the Python it runs on, so launchd restarts it on the new
  version within about 90 seconds; on 2026-12-11 the 3.15.2 to 3.15.3 upgrade left it answering nothing for 3 hours.
- The log no longer fills with tracebacks when the iPad drops a connection (sleep, app closed): 49 on 2026-12-06.
- Clockify tile at 1024x768: the goal lines no longer run out of the tile's bottom and right edge; the stats
  column is wider and tighter, and the goal lines wrap instead of overflowing.
- Tile headers: the right-hand text ("Updated 54 min ago", "3 working") shares the title's 20 px line and starts at
  the same height as the title's capitals, so the space above both matches, on Safari 12 too.

## [0.2.0] - 2026-12-02

### Added
- Weather details as on the phone widget: feels like, UV by day, high and low after sunset (tomorrow's until
  midnight), the next sunset or sunrise, rain chance from 20%; "Everything at once" as a Design option.
- Sessions from every Claude account on the Mac, read from Claude Code's session registry, with the account named
  when two are open; the list survives helper restarts and drops closed terminals after 15 quiet minutes.
- Usage for every account: one bar per window (5-hour, weekly) with time left when two or more accounts report.
- MIT license, contributing and security notes; the project is open source.
- `launchd/desk-panel.plist.example`, a LaunchAgent template for any Mac.
- Direction B page: six iOS Home Screen style tiles (clock, weather, Claude weekly usage, Claude Code sessions,
  Clockify, Mac) and a timers sheet opened from the clock.
- Air quality from Google Air Quality, India's NAQI first, Universal AQI as fallback.
- Clockify: running entry, today and this month, key read fresh from the config each minute.
- Page auto-reload when the served files change.
- Home-screen icon and favicon.

### Changed
- Weather coordinates go out at two decimals.
- README covers setup on any Mac: hook table, the status line usage contract, security notes.
- Weather glyph is a yellow sun or pale moon by default; the white outline stays as a Design option.
- Narrow layouts: one scrolling column under 600 px wide (phone, Split View, zoom), two columns in phone landscape,
  one page scroll in portrait.
- One Claude account shows its weekly limit as a ring with time left ("3 days / 5 hours left").
- The clock scales to fit its box (Safari 12 draws the font wider).

### Fixed
- The icon sprite's inline style was blocked by the page CSP and pushed the board 155 px down.
- Design review (20 checks, five groups): paired text and fill colors in every theme so text on orange, green and
  blue fills passes 4.5:1; red text in Night Dim and orange text in Light now pass; Mac warning labels take their
  color; "Waiting for the Mac" in every tile when the Mac never answered; Clockify, AQI and weather show their age
  when late; a rejected panel key keeps retrying with a pointer to Settings; a finished timer clears on every way
  out; preset chips explain why they are off; the clock no longer forces a layout every second; sessions and
  Clockify redraw only when their content changes.
- The helper drops a Clockify key the service rejects and no longer sends session folders to the page.
- Usage read only from the chosen account's files (`usage_account`), so two Claude accounts no longer alternate.
- States from the v2 audit: banner before the first load, stale dimming that kept text readable, weather error and
  age, sheet focus trap and fade, Change key cancel, timer presets that wiped a running countdown, a finished timer
  that left no trace, keyboard access to the settings radios, sample data leaking to the plain page.

## [0.1.0] - 2026-12-02

### Added
- Standard-library helper: LAN-only page server, Claude Code hook receiver, Mac stats through libSystem, weather.
- First panel page and the v2 redesign (superseded by direction B).
