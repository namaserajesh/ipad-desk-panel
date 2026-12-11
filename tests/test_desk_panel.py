"""Tests for desk_panel.py. Standard library only: python3 -m unittest discover -s tests"""

import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import desk_panel as dp  # noqa: E402


class FakeStats:
    ok = False

    def sample(self, now):
        return {"cpu": 12.5, "load": 1.0}


class ScanFieldsTest(unittest.TestCase):
    def test_reads_fields_and_unescapes(self):
        body = json.dumps({"session_id": "abc", "cwd": "/Users/x/My \"Repo\"", "notification_type": "idle_prompt"})
        fields = dp.scan_fields(body.encode())
        self.assertEqual(fields["session_id"], "abc")
        self.assertEqual(fields["cwd"], '/Users/x/My "Repo"')
        self.assertEqual(fields["notification_type"], "idle_prompt")

    def test_garbage_gives_nothing(self):
        self.assertEqual(dp.scan_fields(b"\xff\xfe not json"), {})


class SessionsTest(unittest.TestCase):
    def setUp(self):
        self.s = dp.Sessions()

    def state(self, now=1000.0):
        return [(r["id"], r["state"], r["detail"]) for r in self.s.snapshot(now)]

    def test_lifecycle(self):
        f = {"session_id": "s1", "cwd": "/a/b/c", "session_title": "My task"}
        self.s.event("start", f, 1000)
        self.assertEqual(self.state(), [("s1", "ready", "")])
        self.s.event("prompt", f, 1001)
        self.s.event("notify", dict(f, notification_type="permission_prompt"), 1002)
        self.assertEqual(self.state(), [("s1", "waiting", "needs permission")])
        self.s.event("tool", f, 1003)   # prompt answered, tool ran
        self.assertEqual(self.state(), [("s1", "working", "")])
        self.s.event("stop", f, 1004)
        self.assertEqual(self.state(), [("s1", "done", "")])
        self.assertEqual(self.s.snapshot(1005)[0]["label"], "My task")
        self.s.event("end", f, 1006)
        self.assertEqual(self.state(), [])

    def test_label_falls_back_to_last_folder(self):
        self.s.event("prompt", {"session_id": "s2", "cwd": "/Users/me/code/desk-panel"}, 1000)
        self.assertEqual(self.s.snapshot(1000)[0]["label"], "desk-panel")

    def test_tool_heartbeat_keeps_since(self):
        f = {"session_id": "s1"}
        self.s.event("prompt", f, 1000)
        self.s.event("tool", f, 1500)
        row = self.s.snapshot(1500)[0]
        self.assertEqual((row["state"], row["since"], row["last"]), ("working", 1000, 1500))

    def test_silent_working_session_becomes_unknown_then_dropped(self):
        self.s.event("prompt", {"session_id": "s1"}, 1000)
        self.assertEqual(self.state(1000 + dp.Sessions.UNKNOWN_AFTER_S + 1)[0][1], "unknown")
        self.assertEqual(self.state(1000 + dp.Sessions.DROP_AFTER_S + 1), [])

    def test_waiting_sorts_first_and_bad_ids_ignored(self):
        self.s.event("prompt", {"session_id": "a"}, 1000)
        self.s.event("notify", {"session_id": "b", "notification_type": "idle_prompt"}, 1001)
        self.s.event("prompt", {"session_id": ""}, 1002)
        self.s.event("prompt", {"session_id": "x" * 101}, 1003)
        self.assertEqual([r["id"] for r in self.s.snapshot(1004)], ["b", "a"])

    def test_unknown_notification_type_changes_nothing(self):
        self.s.event("notify", {"session_id": "a", "notification_type": "auth_success"}, 1000)
        self.assertEqual(self.state(), [])

    def test_cap(self):
        for i in range(dp.Sessions.MAX_SESSIONS + 5):
            self.s.event("prompt", {"session_id": "s%d" % i}, 1000 + i)
        self.assertEqual(len(self.s.snapshot(2000)), dp.Sessions.MAX_SESSIONS)


class UsageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def write(self, window, obj):
        (self.dir / ("claude-usage-claude-%s.json" % window)).write_text(obj if isinstance(obj, str) else json.dumps(obj))

    def test_expired_window_dropped_and_newest_observation_wins(self):
        self.write("five_hour", {"pct": 40, "resets_at": 900, "observed_at": 800})
        self.write("seven_day", {"pct": 12.7, "resets_at": 5000, "observed_at": 850})
        u = dp.read_usage(self.dir, 1000)
        self.assertNotIn("five_hour", u)
        self.assertEqual(u["seven_day"], {"pct": 12.7, "resets_at": 5000})
        self.assertEqual(u["observed_at"], 850)

    def test_one_window_missing_keeps_the_other(self):
        self.write("five_hour", {"pct": 23.5, "resets_at": 5000, "observed_at": 990})
        u = dp.read_usage(self.dir, 1000)
        self.assertEqual(u["five_hour"]["pct"], 23.5)
        self.assertNotIn("seven_day", u)

    def test_other_account_ignored(self):
        (self.dir / "claude-usage-claude-work-seven_day.json").write_text(
            json.dumps({"pct": 24, "resets_at": 5000, "observed_at": 990}))
        self.assertIsNone(dp.read_usage(self.dir, 1000))
        self.assertEqual(dp.read_usage(self.dir, 1000, "claude-work")["seven_day"]["pct"], 24)

    def test_partial_or_missing_files(self):
        self.assertIsNone(dp.read_usage(self.dir, 1000))
        self.write("five_hour", '{"pct": 4')
        self.assertIsNone(dp.read_usage(self.dir, 1000))
        self.write("seven_day", {"pct": None})
        self.assertEqual(dp.read_usage(self.dir, 1000), {"observed_at": None})


class WeatherTest(unittest.TestCase):
    RAW = {"current": {"temperature_2m": 28.4, "apparent_temperature": 26.8, "weather_code": 0, "is_day": 1,
                       "relative_humidity_2m": 27, "uv_index": 4.75},
           "daily": {"time": [1796149800, 1796236200], "temperature_2m_max": [28.4, 29.1],
                     "temperature_2m_min": [14.8, 16.0], "sunrise": [1796174450, 1796260886],
                     "sunset": [1796214406, 1796300816], "uv_index_max": [6.55, 6.45],
                     "precipitation_probability_max": [0, 40]}}

    def test_two_days_with_sun_uv_and_rain(self):
        w = dp.parse_weather(self.RAW, 1796203000)
        self.assertEqual((w["uv"], w["humidity"], w["max"], w["min"]), (4.75, 27, 28.4, 14.8))
        self.assertEqual(len(w["days"]), 2)
        self.assertEqual(w["days"][1], {"start": 1796236200, "max": 29.1, "min": 16.0, "sunrise": 1796260886,
                                        "sunset": 1796300816, "uv_max": 6.45, "rain": 40})

    def test_missing_and_odd_values_become_none(self):
        raw = {"current": {"temperature_2m": "hot", "uv_index": True},
               "daily": {"time": [1796149800], "sunrise": [None], "sunset": []}}
        w = dp.parse_weather(raw, 1)
        self.assertIsNone(w["temp"]); self.assertIsNone(w["uv"])
        self.assertEqual(w["days"][0]["sunrise"], None); self.assertEqual(w["days"][0]["sunset"], None)
        self.assertEqual(dp.parse_weather({}, 1)["days"], [])

    def test_coordinates_sent_at_two_decimals(self):
        self.assertIn("latitude=51.51&longitude=-0.13", dp.WEATHER_URL % (51.5074, -0.1278))


class AirTest(unittest.TestCase):
    SAMPLE = {"indexes": [
        {"code": "uaqi", "aqi": 22, "category": "Low air quality", "dominantPollutant": "pm10"},
        {"code": "ind_cpcb", "aqi": 138, "category": "Moderate air quality", "dominantPollutant": "pm10"}],
        "pollutants": [{"code": "pm10", "displayName": "PM10"}]}

    def test_prefers_indian_naqi(self):
        self.assertEqual(dp.parse_air(self.SAMPLE, 1000), {"aqi": 138, "scale": "NAQI", "level": 3,
                                                          "category": "Moderate", "pollutant": "PM10", "fetched_at": 1000})

    def test_naqi_band_edges(self):
        self.assertEqual([dp.naqi_level(v)[1] for v in (0, 50, 51, 100, 101, 200, 201, 300, 301, 400, 401)],
                         ["Good", "Good", "Satisfactory", "Satisfactory", "Moderate", "Moderate", "Poor", "Poor",
                          "Very poor", "Very poor", "Severe"])

    def test_falls_back_to_universal_aqi(self):
        raw = {"indexes": [self.SAMPLE["indexes"][0]]}
        air = dp.parse_air(raw, 1000)
        self.assertEqual((air["scale"], air["aqi"], air["level"], air["category"], air["pollutant"]),
                         ("UAQI", 22, 4, "Low", "PM10"))

    def test_nothing_usable(self):
        self.assertIsNone(dp.parse_air({}, 1000))
        self.assertIsNone(dp.parse_air({"indexes": [{"code": "ind_cpcb", "aqi": "138"}]}, 1000))


class ClockifyTest(unittest.TestCase):
    MONTH, DAY, NOW = 1000.0, 50000.0, 60000.0

    def entry(self, start, end=None, **extra):
        iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
        e = {"timeInterval": {"start": iso(start), "end": iso(end) if end is not None else None}}
        e.update(extra)
        return e

    def test_totals_clip_to_month_and_day_and_count_running(self):
        entries = [
            self.entry(400, 1600),                     # crosses the month start: 600 s count for the month
            self.entry(10000, 13600),                  # earlier this month: 3,600 s
            self.entry(49000, 51000),                  # crosses midnight: 2,000 s month, 1,000 s today
            self.entry(58000, None, description="Desk Panel", project={"name": "Acme", "color": "#03A9F4"}),
        ]
        out = dp.summarize_entries(entries, self.NOW, self.MONTH, self.DAY)
        self.assertEqual(out["month_s"], 600 + 3600 + 2000 + 2000)
        self.assertEqual(out["today_s"], 1000 + 2000)
        self.assertEqual(out["running"], {"description": "Desk Panel", "start": 58000, "project": "Acme", "color": "#03A9F4"})

    def test_bad_rows_skipped(self):
        out = dp.summarize_entries(["x", {}, {"timeInterval": {"start": "nope"}}], self.NOW, self.MONTH, self.DAY)
        self.assertEqual(out, {"month_s": 0, "today_s": 0, "running": None, "by_project": {}, "by_project_today": {}})

    def test_local_midnights(self):
        month, day = dp.local_midnights(time.mktime((2026, 12, 2, 15, 30, 0, 0, 0, -1)))
        self.assertEqual(time.localtime(month)[:6], (2026, 12, 1, 0, 0, 0))
        self.assertEqual(time.localtime(day)[:6], (2026, 12, 2, 0, 0, 0))

    def test_key_read_fresh_from_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(dp.read_config_value("clockify_api_key", Path(tmp)), "")
            (Path(tmp) / "config.json").write_text(json.dumps({"clockify_api_key": " abc "}))
            self.assertEqual(dp.read_config_value("clockify_api_key", Path(tmp)), "abc")

    def test_pause_until_local_time(self):
        until = time.mktime((2026, 12, 3, 22, 30, 0, 0, 0, -1))
        self.assertTrue(dp.clockify_paused("2026-12-03T22:30", until - 60))
        self.assertFalse(dp.clockify_paused("2026-12-03T22:30", until + 60))   # expired: fetching resumes on its own
        self.assertFalse(dp.clockify_paused("", until - 60))
        self.assertFalse(dp.clockify_paused("tomorrow", until - 60))           # unreadable never pauses for good


class ClientAllowedTest(unittest.TestCase):
    def setUp(self):
        self.app = dp.App(dict(dp.DEFAULT_CONFIG, panel_key="k", hook_secret="h"), stats=FakeStats(),
                          clockify_cache=Path(tempfile.gettempdir()) / "desk-panel-test-no-such-cache.json")
        self.app._nets, self.app._nets_at = [dp.ipaddress.IPv4Network("192.168.1.0/24")], time.time()

    def test_rules(self):
        now = time.time()
        for host, ok in [("127.0.0.1", True), ("::1", True), ("::ffff:127.0.0.1", True),
                         ("192.168.1.20", True), ("::ffff:192.168.1.20", True), ("fe80::1%en1", True),
                         ("192.168.2.20", False), ("100.101.102.103", False), ("8.8.8.8", False),
                         ("2001:db8::1", False), ("not-an-ip", False)]:
            self.assertEqual(self.app.client_allowed(host, now), ok, host)


class GoalsAndToolsTest(unittest.TestCase):
    def test_goal_sums_listed_projects_case_blind(self):
        summary = {"by_project": {"alpha": 7200, "beta": 3600, "other": 9999}, "running": {"project": "Beta"},
                   "by_project_today": {"alpha": 600, "other": 50}}
        goals = dp.clockify_goals(summary, [{"label": "Work", "hours": 100, "projects": ["Alpha", "BETA", "Gamma"]}])
        self.assertEqual(goals, [{"label": "Work", "hours": 100, "month_s": 10800, "today_s": 600, "running": True}])

    def test_summary_splits_today_per_project(self):
        now = time.time()
        month_start, day_start = dp.local_midnights(now)
        iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
        entries = [{"timeInterval": {"start": iso(day_start + 60), "end": iso(day_start + 660)}, "project": {"name": "Alpha"}}]
        if day_start - 7200 >= month_start:   # an earlier entry this month, outside today
            entries.append({"timeInterval": {"start": iso(day_start - 7200), "end": iso(day_start - 3600)}, "project": {"name": "Alpha"}})
        out = dp.summarize_entries(entries, now, month_start, day_start)
        self.assertEqual(out["by_project_today"], {"alpha": 600})
        self.assertEqual(out["by_project"]["alpha"], 600 + (3600 if len(entries) == 2 else 0))

    def test_clockify_cache_round_trip_and_day_rollover(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "clockify-cache.json"
            now = time.time()
            month_start, day_start = dp.local_midnights(now)
            dp.save_clockify_cache(path, {"fetched_at": int(now) - 60, "today_s": 900, "month_s": 5000, "by_project_today": {"a": 900}})
            self.assertEqual(oct(path.stat().st_mode)[-3:], "600")
            self.assertEqual(dp.load_clockify_cache(path, now)["today_s"], 900)
            if day_start - 3600 > month_start:   # same month, an earlier day: today zeroed
                dp.save_clockify_cache(path, {"fetched_at": int(day_start) - 3600, "today_s": 900, "month_s": 5000})
                self.assertEqual(dp.load_clockify_cache(path, now)["today_s"], 0)
            dp.save_clockify_cache(path, {"fetched_at": int(month_start) - 3600, "today_s": 1, "month_s": 1})
            self.assertIsNone(dp.load_clockify_cache(path, now))          # last month: not shown
            path.write_text("not json")
            self.assertIsNone(dp.load_clockify_cache(path, now))

    def test_goal_working_days_passed_through_when_valid(self):
        summary = {"by_project": {"alpha": 3600}, "running": None}
        goals = dp.clockify_goals(summary, [{"label": "W", "hours": 100, "projects": ["Alpha"], "working_days": 22},
                                            {"label": "X", "hours": 10, "projects": ["Alpha"], "working_days": 40}])
        self.assertEqual(goals[0]["working_days"], 22)
        self.assertNotIn("working_days", goals[1])

    def test_bad_goals_skipped(self):
        summary = {"by_project": {"a": 1}, "running": None}
        self.assertEqual(dp.clockify_goals(summary, [{"hours": 0, "projects": ["a"]}, {"hours": 5}, "x"]), [])
        self.assertEqual(dp.clockify_goals(None, [{"hours": 5, "projects": ["a"]}]), [])

    def test_by_project_counts_only_this_month(self):
        entries = [{"timeInterval": {"start": "2026-11-30T23:00:00Z", "end": "2026-12-01T01:00:00Z"}, "project": {"name": "Alpha"}}]
        month_start = dp.parse_iso("2026-12-01T00:00:00Z")
        out = dp.summarize_entries(entries, month_start + 86400, month_start, month_start + 3600 * 20)
        self.assertEqual(out["by_project"], {"alpha": 3600})

    def test_short_tool_names(self):
        self.assertEqual(dp.short_tool("Bash"), "Bash")
        self.assertEqual(dp.short_tool("mcp__claude-in-chrome__computer"), "Claude In Chrome")
        self.assertEqual(dp.short_tool("mcp__plugin_github_github__create_pr"), "Github")
        self.assertEqual(dp.short_tool("<script>"), "script")

    def test_tool_shows_while_working_only(self):
        s = dp.Sessions()
        s.event("tool", {"session_id": "s1", "tool_name": "Edit"}, 100)
        s.event("prompt", {"session_id": "s1"}, 50)
        self.assertEqual(s.snapshot(110)[0]["tool"], "")              # a new prompt clears the last tool
        s.event("tool", {"session_id": "s1", "tool_name": "Edit"}, 120)
        self.assertEqual(s.snapshot(125)[0]["tool"], "Edit")
        s.event("stop", {"session_id": "s1"}, 130)
        self.assertEqual(s.snapshot(135)[0]["tool"], "")

    def test_hook_scan_reads_tool_name(self):
        self.assertEqual(dp.scan_fields(b'{"session_id":"a","tool_name":"Bash","tool_input":{}}')["tool_name"], "Bash")

    def test_rain_hours_parsed(self):
        raw = {"hourly": {"time": [1, 2, 3], "precipitation_probability": [0, 60, None]}}
        self.assertEqual(dp.parse_weather(raw, 0)["rain_hours"], [{"t": 1, "p": 0}, {"t": 2, "p": 60}, {"t": 3, "p": None}])


class RegistryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def entry(self, account, pid, sid, **extra):
        reg = self.home / ("." + account) / "sessions"
        reg.mkdir(parents=True, exist_ok=True)
        data = {"pid": pid, "sessionId": sid, "kind": "interactive", "name": "Theme work", "nameSource": "user",
                "status": "busy", "startedAt": 1000000, "statusUpdatedAt": 2000000}
        data.update(extra)
        (reg / ("%d.json" % pid)).write_text(json.dumps(data))
        (reg / ("%d.abc.key" % pid)).write_text("{not json, must never be read")
        return reg

    def test_live_sessions_from_both_accounts(self):
        me = os.getpid()
        self.entry("claude", me, "aaaa1111")
        self.entry("claude-work", me, "bbbb2222", name="Articles", status="idle")
        self.entry("claude", 2 ** 22 + 12345, "dead0000")                 # no such process
        self.entry("claude-work", os.getppid(), "cccc3333", kind="sdk")       # not interactive
        reg = dp.read_session_registry(dp.claude_accounts(self.home))
        self.assertEqual(set(reg), {"aaaa1111", "bbbb2222"})
        self.assertEqual((reg["bbbb2222"]["account"], reg["bbbb2222"]["status"], reg["aaaa1111"]["started"]),
                         ("claude-work", "idle", 1000.0))

    def test_symlinked_registry_counts_once(self):
        reg = self.entry("claude", os.getpid(), "aaaa1111")
        (self.home / ".claude-work").mkdir()
        (self.home / ".claude-work" / "sessions").symlink_to(reg)
        self.assertEqual(dp.read_session_registry(dp.claude_accounts(self.home))["aaaa1111"]["account"], "claude")

    def test_no_registry_is_none(self):
        self.assertIsNone(dp.read_session_registry(dp.claude_accounts(self.home)))

    def test_snapshot_merges_registry_and_hooks(self):
        s = dp.Sessions()
        s.event("prompt", {"session_id": "aaaa1111", "cwd": "/x/theme"}, 5000)
        s.event("prompt", {"session_id": "gone0000", "cwd": "/x/old"}, 1000)
        reg = {"aaaa1111": {"account": "claude", "name": "Theme work", "named": True, "status": "busy", "started": 900, "updated": 950},
               "bbbb2222": {"account": "claude-work", "name": "Articles", "named": True, "status": "idle", "started": 800, "updated": 4000}}
        rows = {r["id"]: r for r in s.snapshot(5100, reg)}
        self.assertEqual(set(rows), {"aaaa1111", "bbbb2222"})              # quiet hook-only row dropped
        self.assertEqual((rows["aaaa1111"]["label"], rows["aaaa1111"]["state"]), ("Theme work", "working"))
        self.assertEqual((rows["bbbb2222"]["state"], rows["bbbb2222"]["account"]), ("ready", "claude-work"))
        self.assertIn("gone0000", {r["id"] for r in s.snapshot(1100, None)})  # without a registry, hooks alone

    def test_account_labels(self):
        self.assertEqual(dp.account_label("claude", {}), "Main")
        self.assertEqual(dp.account_label("claude-techlila", {}), "Techlila")
        self.assertEqual(dp.account_label("claude-techlila", {"claude-techlila": "TechLila"}), "TechLila")

    def test_usage_for_every_account(self):
        now = time.time()
        for acct, win, pct in (("claude", "seven_day", 23), ("claude-work", "five_hour", 41), ("claude-work", "seven_day", 60)):
            (self.home / ("claude-usage-%s-%s.json" % (acct, win))).write_text(
                json.dumps({"pct": pct, "resets_at": now + 3600, "observed_at": now}))
        (self.home / ".claude").mkdir(); (self.home / ".claude-work").mkdir()
        app = dp.App(dict(dp.DEFAULT_CONFIG, panel_key="k", hook_secret="h"), usage_dir=self.home, stats=FakeStats(), home=self.home)
        usage = app.usage(now)
        self.assertEqual([(u["account"], u["label"]) for u in usage], [("claude", "Main"), ("claude-work", "Work")])
        self.assertEqual((usage[1]["five_hour"]["pct"], usage[1]["seven_day"]["pct"]), (41, 60))


class HttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        (Path(cls.tmp.name) / "claude-usage-claude-five_hour.json").write_text(json.dumps(
            {"pct": 33, "resets_at": time.time() + 3600, "observed_at": time.time()}))
        cfg = dict(dp.DEFAULT_CONFIG, panel_key="panelkey", hook_secret="hooksecret", port=0)
        cls.app = dp.App(cfg, usage_dir=Path(cls.tmp.name), stats=FakeStats(), home=Path(cls.tmp.name))
        cls.server = dp.Server(("::", 0), dp.Handler, cls.app)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def req(self, path, method="GET", body=None, headers=None):
        r = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), data=body, method=method,
                                   headers=headers or {})
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as err:
            with err:
                return err.code, dict(err.headers), err.read()

    def hook(self, event, payload, secret="hooksecret", ctype="application/json", extra=None):
        headers = {"Content-Type": ctype, "X-Desk-Hook": secret}
        headers.update(extra or {})
        return self.req("/hook/" + event, "POST", json.dumps(payload).encode(), headers)[0]

    def test_page_has_csp_and_no_store(self):
        status, headers, body = self.req("/")
        self.assertEqual(status, 200)
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        self.assertIn(b"panel.js", body)
        self.assertEqual(self.req("/../desk_panel.py")[0], 404)

    def test_offline_manifest(self):
        status, headers, body = self.req("/panel.appcache")
        self.assertEqual(status, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/cache-manifest"))
        self.assertEqual(headers["Cache-Control"], "no-cache")
        text = body.decode()
        self.assertTrue(text.startswith("CACHE MANIFEST\n"))
        self.assertIn("# Desk Panel page version %d" % dp.web_version(), text)
        for name in dp.APPCACHE_FILES:
            self.assertIn(name, text)
            self.assertIn("/" + name, dp.STATIC_FILES)   # every cached file is one the server actually serves
        self.assertIn("NETWORK:\n*", text)                # /api/data always goes to the Mac
        self.assertNotIn("api", text)
        self.assertIn(b'manifest="panel.appcache"', self.req("/")[2])

    def test_dropped_connections_are_not_logged(self):
        import io
        from contextlib import redirect_stderr
        buf = io.StringIO()
        with redirect_stderr(buf):
            try:
                raise BrokenPipeError(32, "Broken pipe")
            except BrokenPipeError:
                self.server.handle_error(None, ("::1", 1))
        self.assertEqual(buf.getvalue(), "")

    def test_data_needs_key(self):
        self.assertEqual(self.req("/api/data")[0], 401)
        self.assertEqual(self.req("/api/data", headers={"X-Panel-Key": "wrong"})[0], 401)
        status, headers, body = self.req("/api/data", headers={"X-Panel-Key": "panelkey"})
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        data = json.loads(body)
        self.assertEqual(data["usage"][0]["five_hour"]["pct"], 33)
        self.assertEqual((data["usage"][0]["account"], data["usage"][0]["label"]), ("claude", "Main"))
        self.assertFalse(data["weather_configured"])
        self.assertGreater(data["web_version"], 0)

    def test_hook_auth_and_effect(self):
        self.assertEqual(self.hook("prompt", {"session_id": "h1"}, secret="nope"), 401)
        self.assertEqual(self.hook("prompt", {"session_id": "h1"}, ctype="text/plain"), 415)
        self.assertEqual(self.hook("prompt", {"session_id": "h1"}, extra={"Origin": "http://evil.example"}), 415)
        self.assertEqual(self.hook("bogus", {"session_id": "h1"}), 404)
        self.assertEqual(self.hook("prompt", {"session_id": "h1", "cwd": "/x/y"}), 200)
        data = json.loads(self.req("/api/data", headers={"X-Panel-Key": "panelkey"})[2])
        self.assertIn(("h1", "working"), [(s["id"], s["state"]) for s in data["sessions"]])

    def test_large_tool_body_is_drained(self):
        payload = {"session_id": "big", "cwd": "/x", "tool_response": "y" * (3 * 1024 * 1024)}
        self.assertEqual(self.hook("tool", payload), 200)

    def test_oversize_body_refused(self):
        status = self.req("/hook/tool", "POST", b"{}", {"Content-Type": "application/json", "X-Desk-Hook": "hooksecret",
                                                        "Content-Length": str(dp.HOOK_MAX_BODY + 1)})[0]
        self.assertEqual(status, 413)


class ConfigTest(unittest.TestCase):
    def test_creates_secrets_with_mode_600(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dp.load_config(Path(tmp))
            self.assertEqual(len(cfg["panel_key"]), 16)
            self.assertEqual(oct(os.stat(Path(tmp) / "config.json").st_mode & 0o777), "0o600")
            self.assertEqual(dp.load_config(Path(tmp))["hook_secret"], cfg["hook_secret"])


class DueTest(unittest.TestCase):
    TODAY = dp.date(2026, 12, 3)

    def test_window_order_and_title_cleanup(self):
        items = [
            {"title": "Later thing (due 2026-12-20)", "repository": {"nameWithOwner": "o/a"}, "number": 1},
            {"title": "Tomorrow (due 2026-12-04)", "repository": {"nameWithOwner": "o/b"}, "number": 2},
            {"title": "Late\x07 one (due 2026-12-01)", "repository": {"nameWithOwner": "o/c"}, "number": 3},
            {"title": "Edge of the week (due 2026-12-10)", "repository": {"nameWithOwner": "o/d"}, "number": 4},
            {"title": "No date here", "repository": {"nameWithOwner": "o/e"}, "number": 5},
            {"title": "Bad date (due 2026-02-30)", "repository": {"nameWithOwner": "o/f"}, "number": 6},
            "not a dict",
        ]
        rows = dp.parse_due_issues(items, self.TODAY)
        self.assertEqual([r["number"] for r in rows], [3, 2, 4])
        self.assertEqual(rows[0], {"title": "Late  one", "repo": "c", "number": 3, "due": "2026-12-01"})

    def test_days_worked_out_at_serve_time(self):
        rows = [{"title": "x", "repo": "r", "number": 1, "due": "2026-12-04"}]
        self.assertEqual(dp.due_with_days(rows, self.TODAY)[0]["days"], 1)
        self.assertEqual(dp.due_with_days(rows, dp.date(2026, 12, 5))[0]["days"], -1)

    def test_garbage_input_gives_nothing(self):
        self.assertEqual(dp.parse_due_issues(None, self.TODAY), [])
        self.assertEqual(dp.parse_due_issues({"title": "x (due 2026-12-03)"}, self.TODAY), [])

    def test_off_by_default_and_in_data(self):
        self.assertFalse(dp.DEFAULT_CONFIG["github_due"])
        with tempfile.TemporaryDirectory() as tmp:
            app = dp.App({"panel_key": "k"}, usage_dir=Path(tmp), stats=FakeStats(), home=Path(tmp),
                         clockify_cache=Path(tmp) / "c.json")
            data = app.data(time.time())
            self.assertIsNone(data["due"])
            self.assertEqual(data["due_state"], "off")

    def test_find_gh_ignores_missing_configured_path(self):
        self.assertNotEqual(dp.find_gh("/nonexistent/gh"), "/nonexistent/gh")


class TrustedIpTest(unittest.TestCase):
    def app(self, ips):
        tmp = tempfile.mkdtemp()
        return dp.App({"panel_key": "k", "trusted_ips": ips}, usage_dir=Path(tmp), stats=FakeStats(), home=Path(tmp),
                      clockify_cache=Path(tmp) / "c.json")

    def test_listed_lan_address_only(self):
        app = self.app(["192.168.1.20"])
        self.assertTrue(app.trusted_ip("192.168.1.20"))
        self.assertTrue(app.trusted_ip("::ffff:192.168.1.20"))   # how the dual-stack socket reports IPv4
        self.assertFalse(app.trusted_ip("192.168.1.21"))
        self.assertFalse(app.trusted_ip("not an ip"))

    def test_host_must_name_the_mac_directly(self):
        for ok in ("192.168.1.8:8790", "192.168.1.8", "[fe80::1]:8790", "localhost:8790", "iMac.local:8790"):
            self.assertTrue(dp.host_is_direct(ok), ok)
        for bad in ("evil.example:8790", "evil.example", "192.168.1.8.nip.io:8790", "", "[broken"):
            self.assertFalse(dp.host_is_direct(bad), bad)

    def test_loopback_never_trusted_and_off_by_default(self):
        self.assertFalse(self.app(["127.0.0.1"]).trusted_ip("127.0.0.1"))
        self.assertFalse(self.app([]).trusted_ip("192.168.1.20"))
        self.assertEqual(dp.DEFAULT_CONFIG["trusted_ips"], [])

class PythonWatchTest(unittest.TestCase):
    def test_running_python_is_present(self):
        self.assertFalse(dp.python_files_gone(os.path.dirname(os.__file__)))

    def test_deleted_folder_is_noticed(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "os.py").write_text("")
            self.assertFalse(dp.python_files_gone(tmp))
        self.assertTrue(dp.python_files_gone(tmp))   # the folder is gone now


@unittest.skipUnless(sys.platform == "darwin", "macOS only")
class MemoryPressureTest(unittest.TestCase):
    def test_reads_a_percent_and_a_level(self):
        pct, level = dp.MacStats().memory_pressure()
        self.assertTrue(0 <= pct <= 100)
        self.assertIn(level, (1, 2, 4))


if __name__ == "__main__":
    unittest.main()
