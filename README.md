# Desk Panel

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Standard library only](https://img.shields.io/badge/dependencies-none-2ea44f)
![Safari 12](https://img.shields.io/badge/Safari-12%2B-006CFF?logo=safari&logoColor=white)
![Claude Code](https://img.shields.io/badge/Claude%20Code-hooks-D97757)
![License: MIT](https://img.shields.io/badge/license-MIT-blue)

Turn an old iPad into an always-on desk panel, laid out like iOS Home Screen widgets: the time and date, weather
with air quality, Claude weekly usage, live Claude Code sessions, Clockify (the running timer, today and this
month), and Mac CPU, memory, disk and network. Tapping the clock opens a stopwatch, timer and focus timer.

Built for an iPad Mini 2 stuck on iOS 12.5.7, so the page runs on Safari 12: plain ES5, no build step, no frameworks.
Any newer iPad, phone or browser works too; under 600 px wide the panel becomes one scrolling column.

A small Python helper on the Mac serves the page over your home Wi-Fi only. Claude Code reports session events to it
through `type: "http"` hooks; usage comes from the numbers Claude Code already hands your status line script. The
helper never reads Claude credentials, has no dependencies and starts no subprocesses (Mac stats come from
libSystem through `ctypes`).

## Run it

```sh
git clone https://github.com/namaserajesh/ipad-desk-panel.git desk-panel && cd desk-panel
python3 desk_panel.py                 # first run writes ~/.config/desk-panel/config.json (mode 600)
python3 desk_panel.py --show-secrets  # the panel key for the iPad and the hook secret
```

Set `latitude`, `longitude` and `place` in the config for weather, then restart the helper.

On the iPad, open `http://<mac-name>.local:8790/` in Safari (the Mac's Bonjour name from System Settings > General > Sharing; unlike its IP address, it survives a router handing out a new address; iOS 12 may not open `.local` names, so there use `http://<mac-ip>:8790/` with a fixed address for the Mac, see below), then Share > Add to Home Screen and open it from that icon (full
screen). Type the panel key there: a home-screen app keeps its own storage, separate from Safari. The page keeps an
offline copy on the iPad (Application Cache, which iOS 12 Safari supports over plain http), so after its first good
load the icon opens even while the Mac is off, shows "Can't reach the Mac", and fills in once the Mac answers. If the
icon still opens blank (no copy saved yet), double-click Home, swipe Desk Panel up and tap the icon again. Set Auto-Lock to
Never; Guided Access (triple-click Home) keeps it on the panel. A fixed address for the Mac is only needed if you use
its IP address instead. A DHCP reservation on the router works only for the Mac's hardware Wi-Fi address (a Private
Wi-Fi Address can change and move the Mac); where the router locks that page, set it on the Mac: System Settings >
Wi-Fi > Details > TCP/IP > Configure IPv4 > Using DHCP with manual address, or
`sudo networksetup -setmanualwithdhcprouter Wi-Fi <ip>` (undo: `sudo networksetup -setdhcp Wi-Fi`).

The page reloads itself when the files in `web/` change, so an update reaches the iPad within one poll.

## Config (`~/.config/desk-panel/config.json`)

| Key | Use | Takes effect |
|---|---|---|
| `latitude`, `longitude`, `place` | Weather (Open-Meteo) and air quality; sent rounded to two decimals | Restart |
| `night_start_hour`, `night_end_hour` | Night style window (22 and 7) | Restart |
| `clock_24h` | Default clock; the iPad's Settings override it | Restart |
| `usage_accounts` | Claude accounts whose usage to show, by config folder name without the dot (`claude`, `claude-work`); empty shows every account found | Restart |
| `account_labels` | Names for accounts, e.g. `{"claude-work": "Work"}`; default `Main` for `~/.claude`, else the folder suffix | Restart |
| `clockify_goals` | Monthly hour goals by Clockify project, e.g. `[{"label": "Work", "hours": 100, "projects": ["Project A", "Project B"]}]`; the first shows under the month total with its pace; add `"working_days": 22` to pace it by weekdays (goal ÷ 22 per Monday-to-Friday day already over) instead of evenly over the calendar month | Restart |
| `clockify_api_key` | Clockify > Profile settings > API; leave empty to hide the numbers | Within a minute |
| `clockify_paused_until` | Local time such as `"2026-12-03T22:30"`: no Clockify calls until then (the last figures stay on screen), so another script on the same key gets the hourly cap; fetching resumes on its own afterwards | Within a minute, after a restart onto this version |
| `github_due` | `true` lists, under the sessions, your open GitHub issues whose title ends `(due YYYY-MM-DD)` and fall due within a week (overdue included), soonest first: the same `gh search issues --author=@me` the daily pending reminder uses. Needs the `gh` CLI signed in; one search every 10 minutes while the iPad is watching. Default `false` | Restart |
| `trusted_ips` | LAN addresses answered without the panel key, e.g. `["192.168.1.20"]` for the iPad, so a re-added home-screen icon needs no typing; every other device still needs the key, and a trusted device that moves to another address just asks for it once. The Mac's own loopback never counts, and keyless access needs the page opened by IP, `localhost` or a `.local` name (a DNS-rebinding page arrives under its own domain and is refused) | Restart |
| `gh_path` | Path to `gh` if it is not in `/opt/homebrew/bin`, `/usr/local/bin` or `/usr/bin` | Restart |
| `aqi_key_file` | File holding a Google Air Quality API key (sent as a header only); no key, no AQI | Next fetch |
| `panel_key`, `hook_secret` | Generated; the iPad key and the hooks' header | Restart |

Outbound calls happen only while the iPad is polling: Open-Meteo every 15 min, Google Air Quality every 30 min (at
most 48 a day, inside the free quota), Clockify 10 times an hour, every 6 minutes (backing off on HTTP 429; a Free Clockify workspace may be capped at 30 API calls an hour, and other scripts using the same key need room). Air quality uses India's NAQI bands where Google
returns them and the Universal AQI elsewhere.

## Claude Code wiring

**Hooks.** Add one `type: "http"` hook per event to `~/.claude/settings.json`, each posting to
`http://127.0.0.1:8790/hook/<name>` with the header `X-Desk-Hook: <hook_secret>`:

| Event | Matcher | `<name>` |
|---|---|---|
| `SessionStart` | | `start` |
| `UserPromptSubmit` | | `prompt` |
| `PostToolUse` | `*` | `tool` |
| `Notification` | `permission_prompt\|idle_prompt` | `notify` |
| `Stop` | | `stop` |
| `StopFailure` | | `stopfail` |
| `SessionEnd` | | `end` |

```json
{ "type": "http", "url": "http://127.0.0.1:8790/hook/start", "timeout": 3,
  "headers": { "X-Desk-Hook": "<hook_secret>" } }
```

**Sessions.** Every open session is listed from Claude Code's own session registry (`sessions/<pid>.json` in each
`~/.claude` and `~/.claude-*` folder; only the name, status and times are read, never the `.key` files), so a helper
restart forgets nothing. Hooks add the live state. With two accounts open, each row names its account.

**Usage.** Claude Code passes `rate_limits` to your status line script on stdin. Have the script write one small
file per window to `~/.claude/state/` (override with `DESK_PANEL_USAGE_DIR`), named after the config folder without
its dot, so a second account never mixes in:

```sh
acct="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"; acct="${acct%/}"; acct="${acct##*/}"; acct="${acct#.}"
echo "$input" | jq -c '.rate_limits.seven_day // empty
  | {pct: (.used_percentage | floor), resets_at: (.resets_at | floor), observed_at: (now | floor)}' \
  > "$HOME/.claude/state/claude-usage-$acct-seven_day.json.tmp" \
  && [ -s "$HOME/.claude/state/claude-usage-$acct-seven_day.json.tmp" ] \
  && mv "$HOME/.claude/state/claude-usage-$acct-seven_day.json.tmp" "$HOME/.claude/state/claude-usage-$acct-seven_day.json"
```

The same shape with `five_hour` adds the 5-hour window. Files past their reset time are ignored. With two or more
accounts the tile shows one bar per window, each with its time left.

## Start at login

`launchd/desk-panel.plist.example` is a LaunchAgent template: fill in the paths named in its comment, copy it to
`~/Library/LaunchAgents/local.desk-panel.plist` and load it with `launchctl bootstrap gui/$(id -u) <plist>`.
Restart with `launchctl kickstart -k gui/$(id -u)/local.desk-panel`.

Remove: delete the hook entries and the usage lines in your status line script, `launchctl bootout` the plist and
delete it, then delete `~/.config/desk-panel/`.

## Security

The helper answers only addresses on the Mac's own subnets and loopback. The page needs the panel key on every data
request, and hooks need the hook secret; both are random and stored in a mode-600 config. The page has a strict
Content Security Policy (no inline scripts or styles). Nothing is sent anywhere except the three outbound calls
above.

## Design

`DESIGN.md` holds the design system and decision log; `references.md` the design references. `/?design=1` opens the
Design control (open choices and sample states; sample data never shows on the plain page).

## Tests

```sh
python3 -m unittest discover -s tests
npx --yes acorn@8 --ecma5 --silent web/panel.js   # Safari 12 parse check, one file at a time
npx --yes acorn@8 --ecma5 --silent web/design.js
```

## License

[MIT](LICENSE)
