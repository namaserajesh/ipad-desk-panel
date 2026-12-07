/* Desk Panel page script, direction B (Home Screen widgets). ES5 only: Safari 12 on iOS 12.5.7 (iPad Mini 2) must
   parse every line. No let/const, arrow functions, template literals, classes, fetch() or Promise-only APIs.
   All data is rendered with textContent or DOM nodes, never innerHTML. Design rules: DESIGN.md. */
(function () {
  'use strict';

  var POLL_MS = 3000;
  var STALE_CLOCKIFY_S = 900;   // past this the Clockify figures stop counting and say how old they are
  var STORE = { key: 'deskPanelKey', timers: 'deskPanelTimers', tab: 'deskPanelTab', prefs: 'deskPanelPrefs',
    design: 'deskPanelDesign' };
  var SVGNS = 'http://www.w3.org/2000/svg';
  var XLINK = 'http://www.w3.org/1999/xlink';
  var DAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
  var MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
    'October', 'November', 'December'];
  var USAGE_C = 2 * Math.PI * 42;
  var MAC_C = 2 * Math.PI * 39;

  // Design control choices. Sample-data and preview keys count only on /?design=1, so they never leak to the live page.
  var DESIGN_MODE = /[?&]design=1\b/.test(window.location.search);
  var DESIGN_DEFAULTS = { seconds: 'hide', clockWeight: 'semibold', weather: 'sky', weatherIcon: 'color', frame: 'auto',
    previewNight: 'off', demoSessions: 'live', demoUsage: 'live', demoConnection: 'live', demoClockify: 'live',
    demoAqi: 'live', weatherDetail: 'now', demoWeather: 'live', demoDue: 'live' };
  var DEMO_KEYS = { previewNight: 1, demoSessions: 1, demoUsage: 1, demoConnection: 1, demoClockify: 1, demoAqi: 1,
    demoWeather: 1, demoDue: 1 };

  // conn: loading | live | offline | error | auth
  var state = { data: null, conn: 'loading', lastOk: 0, everLoaded: false, failures: 0, skew: 0, pollTimer: null,
    statsWaitSince: 0, webVersion: 0, authDismissed: false };
  var design = readJson(STORE.design, {});
  var prefs = readJson(STORE.prefs, {});

  function $(id) { return document.getElementById(id); }
  function setText(node, text) { if (typeof node === 'string') { node = $(node); } if (node && node.textContent !== text) { node.textContent = text; } }
  function setAttr(node, name, value) { if (node.getAttribute(name) !== value) { node.setAttribute(name, value); } }
  function setHidden(node, value) { if (typeof node === 'string') { node = $(node); } if (node.hidden !== value) { node.hidden = value; } }
  function setClass(node, value) { if (node.className !== value) { node.className = value; } }
  function pad2(n) { return n < 10 ? '0' + n : String(n); }
  function nowMs() { return new Date().getTime(); }
  function serverNow() { return (nowMs() + state.skew) / 1000; }
  function storeGet(key) { try { return window.localStorage.getItem(key); } catch (e) { return null; } }
  function storeSet(key, value) { try { window.localStorage.setItem(key, value); } catch (e) { /* private mode */ } }
  function readJson(key, fallback) { try { return JSON.parse(storeGet(key)) || fallback; } catch (e) { return fallback; } }
  function d(key) {
    if (DEMO_KEYS[key] && !DESIGN_MODE) { return DESIGN_DEFAULTS[key]; }
    return design.hasOwnProperty(key) ? design[key] : DESIGN_DEFAULTS[key];
  }
  function clock24() { return prefs.clock ? prefs.clock === '24' : !!(state.data && state.data.clock_24h); }
  // the Mac has never answered and is not answering now: every tile says so instead of looking like it is loading
  function waiting() { return !state.data && (state.conn === 'offline' || state.conn === 'error' || state.conn === 'auth'); }
  function setTileState(id, value) { setAttr($(id), 'data-state', value); }
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined) { node.textContent = text; }
    return node;
  }
  function clear(node) { while (node.firstChild) { node.removeChild(node.firstChild); } }
  function svgUse(symbol, cls) {
    var svg = document.createElementNS(SVGNS, 'svg');
    svg.setAttribute('class', cls);
    svg.setAttribute('aria-hidden', 'true');
    var use = document.createElementNS(SVGNS, 'use');
    use.setAttributeNS(XLINK, 'xlink:href', '#' + symbol);
    svg.appendChild(use);
    return svg;
  }
  function setUse(svg, symbol) {
    var use = svg.firstChild;
    if (use.getAttributeNS(XLINK, 'href') !== '#' + symbol) { use.setAttributeNS(XLINK, 'xlink:href', '#' + symbol); }
  }

  // ---- formatting ----
  function timeParts(date) {
    var h = date.getHours(), m = pad2(date.getMinutes());
    if (clock24()) { return { main: pad2(h) + ':' + m, ampm: '' }; }
    var ampm = h < 12 ? 'AM' : 'PM';
    h = h % 12; if (h === 0) { h = 12; }
    return { main: h + ':' + m, ampm: ampm };
  }
  function shortTime(date) { var t = timeParts(date); return t.main + (t.ampm ? ' ' + t.ampm : ''); }
  function hourLabel(h) { var dt = new Date(); dt.setHours(h, 0, 0, 0); return shortTime(dt).replace(':00', ''); }
  function mins(seconds) {   // rows: "7 min", "2 h 10 min", "3 d 4 h"
    seconds = Math.max(0, Math.round(seconds));
    var days = Math.floor(seconds / 86400), h = Math.floor((seconds % 86400) / 3600), m = Math.floor((seconds % 3600) / 60);
    if (days > 0) { return days + ' d ' + h + ' h'; }
    if (h > 0) { return h + ' h ' + m + ' min'; }
    return m > 0 ? m + ' min' : 'under 1 min';
  }
  function hoursMins(seconds) {   // goal pace stays in hours past a day: "35 h 27 min", never "1 d 11 h"
    seconds = Math.max(0, Math.round(seconds));
    var h = Math.floor(seconds / 3600), m = Math.floor((seconds % 3600) / 60);
    return h > 0 ? h + ' h ' + m + ' min' : m + ' min';
  }
  function hm(seconds) { seconds = Math.max(0, Math.floor(seconds)); return Math.floor(seconds / 3600) + ' h ' + Math.floor((seconds % 3600) / 60) + ' m'; }
  function ago(seconds) { return seconds < 60 ? 'just now' : mins(seconds) + ' ago'; }
  // base 1000 for disk and network (as macOS shows them), 1024 for memory (a 16 GB Mac must read "16 GB")
  function bytes(n, base) {
    if (n === null || n === undefined) { return 'n/a'; }
    base = base || 1000;
    var units = ['B', 'KB', 'MB', 'GB', 'TB'], i = 0;
    while (n >= base && i < units.length - 1) { n = n / base; i++; }
    return (n >= 100 || i === 0 || n === Math.round(n) ? Math.round(n) : n.toFixed(1)) + ' ' + units[i];
  }
  function clockMs(ms, tenths) {
    ms = Math.max(0, ms);
    var total = tenths ? Math.floor(ms / 100) : Math.ceil(ms / 1000);
    var t = tenths ? total % 10 : 0, s = tenths ? Math.floor(total / 10) : total;
    var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    var out = (h > 0 ? h + ':' + pad2(m) : String(m)) + ':' + pad2(sec);
    return tenths ? out + '.' + t : out;
  }
  function hms(seconds) {
    seconds = Math.max(0, Math.floor(seconds));
    return Math.floor(seconds / 3600) + ':' + pad2(Math.floor((seconds % 3600) / 60)) + ':' + pad2(seconds % 60);
  }
  // warn and bad thresholds: macOS keeps memory high on purpose, so 82 % memory is normal
  var LEVELS = { usage: [75, 90], cpu: [70, 90], mem: [90, 97], disk: [85, 95] };
  function levelClass(pct, kind, normal) {
    var t = LEVELS[kind];
    return pct >= t[1] ? 'c-bad' : pct >= t[0] ? 'c-warn' : normal;
  }

  // ---- classes ----
  function setVh() { document.documentElement.style.setProperty('--vh', (window.innerHeight * 0.01) + 'px'); }
  function isNight() {
    if (d('previewNight') === 'on') { return true; }
    var night = (state.data && state.data.night) || [22, 7];
    var h = new Date().getHours();
    return night[0] > night[1] ? (h >= night[0] || h < night[1]) : (h >= night[0] && h < night[1]);
  }
  function shownConn() {   // the sample switch can preview offline or error over live data
    return state.conn === 'live' && d('demoConnection') !== 'live' ? d('demoConnection') : state.conn;
  }
  function applyClasses() {
    var b = document.body, frame = d('frame');
    var w = window.innerWidth, h = window.innerHeight;
    var narrow = frame === 'auto' && w < 600;
    var portrait = !narrow && (frame === 'portrait' || (frame === 'auto' && (h > w * 1.05 || h < 600)));
    var conn = shownConn();
    var classes = {
      'theme-dark': (prefs.theme || 'dark') === 'dark', 'theme-light': prefs.theme === 'light',
      'night': isNight() && (prefs.night || 'dim') !== 'off',   // Dim by default; Red only when picked in Settings
      'night-dim': (prefs.night || 'dim') === 'dim', 'night-red': prefs.night === 'red',
      'clock-light': d('clockWeight') === 'light', 'seconds-show': d('seconds') === 'show',
      'weather-plain': d('weather') === 'plain', 'wx-icon-color': d('weatherIcon') === 'color',
      'portrait': portrait, 'narrow': narrow,
      'is-stale': conn === 'offline' || conn === 'error' || conn === 'auth',
      'never-loaded': waiting()
    };
    for (var c in classes) { if (classes.hasOwnProperty(c) && b.classList.contains(c) !== !!classes[c]) { b.classList.toggle(c, !!classes[c]); } }
    setAttr(b, 'data-conn', state.conn);
  }

  // ---- clock ----
  // Safari 12 draws SF wider than desktop Chrome, so the clock shrinks to fit its half of the tile instead of
  // running into the calendar divider ("12:40 PM" is the widest case). The box width is measured only on render
  // and resize, so the 250 ms tick never forces a layout.
  var AMPM_PX = 26, fitKey = '', fitWidth = 0;
  function fitClock(force) {
    var box = $('timers-open'), line = box.querySelector('.clock-time');
    if (force || !fitWidth) { fitWidth = box.clientWidth; }
    var key = $('clock-time').textContent + $('clock-ampm').textContent + '|' + fitWidth + '|' + document.body.className;
    if (!force && key === fitKey) { return; }
    fitKey = key;
    var base = document.body.classList.contains('narrow') ? 72 : 96;
    line.style.fontSize = base + 'px'; $('clock-ampm').style.fontSize = AMPM_PX + 'px';
    var room = fitWidth - 24, width = line.offsetWidth;
    if (room > 0 && width > room) {
      var scale = room / width;
      line.style.fontSize = Math.floor(base * scale) + 'px';
      $('clock-ampm').style.fontSize = Math.floor(AMPM_PX * scale) + 'px';
    }
  }
  function renderClock(force) {
    var now = new Date(), t = timeParts(now);
    setText('clock-time', t.main);
    setText('clock-ampm', t.ampm);
    if (document.body.classList.contains('seconds-show')) { setText('clock-sec', pad2(now.getSeconds())); }
    fitClock(force);
    setText('cal-dow', DAYS[now.getDay()]);
    setText('cal-day', String(now.getDate()));
    setText('cal-mon', MONTHS[now.getMonth()]);
    setText('cal-full', DAYS[now.getDay()] + ', ' + now.getDate() + ' ' + MONTHS[now.getMonth()]);
  }

  // ---- weather and AQI ----
  function weatherInfo(code, isDay) {
    var night = isDay === 0;
    if (code === 0 || code === 1) { return { text: code === 0 ? 'Clear' : 'Mostly clear', icon: night ? 'i-moon' : 'i-sun', sky: night ? 'night' : 'clear' }; }
    if (code === 2) { return { text: 'Partly cloudy', icon: night ? 'i-cloud-moon' : 'i-cloud-sun', sky: night ? 'night' : 'clear' }; }
    var sky = night ? 'night' : 'grey';
    if (code === 3) { return { text: 'Cloudy', icon: 'i-cloud', sky: sky }; }
    if (code === 45 || code === 48) { return { text: 'Fog', icon: 'i-fog', sky: sky }; }
    if (code >= 51 && code <= 57) { return { text: 'Drizzle', icon: 'i-drizzle', sky: sky }; }
    if ((code >= 61 && code <= 67) || (code >= 80 && code <= 82)) { return { text: code >= 80 ? 'Showers' : 'Rain', icon: 'i-rain', sky: sky }; }
    if ((code >= 71 && code <= 77) || code === 85 || code === 86) { return { text: 'Snow', icon: 'i-snow', sky: sky }; }
    if (code >= 95) { return { text: 'Thunderstorm', icon: 'i-bolt', sky: sky }; }
    return { text: '', icon: 'i-cloud', sky: sky };
  }
  function demoAir(air) {
    var pick = { good: [42, 1, 'Good'], poor: [256, 4, 'Poor'], severe: [431, 6, 'Severe'] }[d('demoAqi')];
    return pick ? { aqi: pick[0], level: pick[1], category: pick[2], scale: 'NAQI', pollutant: 'PM2.5', fetched_at: serverNow() } : air;
  }
  // UV bands (WHO): the dot reuses the AQI colors, so amber starts at 3 and red at 8 as on the phone widget.
  function uvLevel(uv) {
    var u = Math.round(uv);
    if (u <= 2) { return { cls: 'aqi-1', word: 'Low' }; }
    if (u <= 5) { return { cls: 'aqi-3', word: 'Moderate' }; }
    if (u <= 7) { return { cls: 'aqi-4', word: 'High' }; }
    if (u <= 10) { return { cls: 'aqi-5', word: 'Very high' }; }
    return { cls: 'aqi-6', word: 'Extreme' };
  }
  // The phone widget's rule, by the clock: day = sunrise to sunset; evening = sunset to midnight (the next sunrise and
  // tomorrow's high and low); night = midnight to sunrise (today's sunrise, high and low).
  function weatherRule(w, now) {
    var days = w.days || [], i = 0;
    while (i + 1 < days.length && now >= days[i + 1].start) { i += 1; }
    var today = days[i], next = days[i + 1] || null;
    if (!today) { return null; }
    var phase = today.sunrise && now < today.sunrise ? 'night' : today.sunset && now >= today.sunset ? 'evening' : 'day';
    var sun = phase === 'night' ? { kind: 'sunrise', at: today.sunrise }
      : phase === 'day' ? { kind: 'sunset', at: today.sunset }
      : { kind: 'sunrise', at: next ? next.sunrise : null };
    var view = phase === 'evening' && next ? next : today;
    return { phase: phase, sun: sun.at ? sun : null, view: view, tomorrow: view === next };
  }
  // Sample weather for the Design control: a fixed day (sunrise 6:48 AM, sunset 6:06 PM) seen at a chosen hour.
  function demoWeather() {
    var pick = d('demoWeather');
    if (!pick || pick === 'live') { return null; }
    var m = new Date(); m.setHours(0, 0, 0, 0);
    var s0 = Math.floor(m.getTime() / 1000), rain = pick === 'rain', day = pick === 'day' || rain;
    function oneDay(offset, hi, lo, chance) {
      return { start: s0 + offset, max: hi, min: lo, sunrise: s0 + offset + 24480, sunset: s0 + offset + 65160, uv_max: 7.2, rain: chance };
    }
    return {
      now: s0 + { day: 13.5, evening: 20.5, night: 2.5, rain: 15 }[pick] * 3600,
      w: { temp: rain ? 24 : day ? 31 : 21, feels: rain ? 26 : day ? 34 : 21, code: rain ? 61 : 0, is_day: day ? 1 : 0,
        humidity: rain ? 88 : 34, uv: rain ? 2.1 : day ? 6.4 : 0, max: 31, min: 18,
        days: [oneDay(0, 31, 18, rain ? 80 : 0), oneDay(86400, 30, 17, 10)], fetched_at: serverNow(),
        rain_hours: rain ? [{ t: s0 + 16 * 3600, p: 70 }, { t: s0 + 17 * 3600, p: 85 }] : [] }
    };
  }
  function tempPair(dd) {
    return dd && typeof dd.max === 'number' && typeof dd.min === 'number' ? 'H:' + Math.round(dd.max) + '°  L:' + Math.round(dd.min) + '°' : '';
  }
  // the first of the next 12 hours with a 40% or better chance of rain
  function nextRain(w, now) {
    var hs = w.rain_hours || [];
    for (var i = 0; i < hs.length; i++) {
      if (typeof hs[i].p === 'number' && hs[i].p >= 40 && hs[i].t + 3600 > now) { return hs[i]; }
    }
    return null;
  }
  function renderWeatherDetails(w, now, age) {
    var rule = weatherRule(w, now), all = d('weatherDetail') === 'all';
    var soon = nextRain(w, now);
    var soonAt = soon ? (soon.t <= now ? 'now' : shortTime(new Date(soon.t * 1000)).replace(':00', '')) : '';
    var rain = soon ? Math.round(soon.p) : null;
    var feels = typeof w.feels === 'number' ? 'Feels ' + Math.round(w.feels) + '°' : '';
    var info = weatherInfo(w.code, w.is_day);
    var first = all || rain === null ? info.text : (soonAt === 'now' ? 'Rain likely now' : 'Rain ~' + soonAt);
    setText('wx-text', [first, feels].filter(Boolean).join(' · ') + (age > 3600 ? ' · ' + ago(age) : ''));
    var uv = typeof w.uv === 'number' ? uvLevel(w.uv) : null;
    var sunText = rule && rule.sun ? shortTime(new Date(rule.sun.at * 1000)) : '';
    var sunName = rule && rule.sun ? (rule.sun.kind === 'sunset' ? 'Sunset' : 'Sunrise') : '';
    var sunIcon = rule && rule.sun ? 'i-' + rule.sun.kind : 'i-sunset';
    setHidden('wx-grid', !all); setHidden('wx-now', all); setHidden('wx-sun', all || !sunText);
    if (all) {
      var uvDay = !!uv && (!rule || rule.phase === 'day');   // UV 0 after sunset says nothing
      setHidden('wx-g-uv', !uvDay);
      if (uvDay) {
        setClass($('wx-g-uv-dot'), 'dot ' + uv.cls);
        setText('wx-g-uv-text', 'UV ' + Math.round(w.uv));
        setText('wx-g-uv-sr', 'UV index ' + Math.round(w.uv) + ', ' + uv.word.toLowerCase());
      }
      setHidden('wx-g-sun', !sunText);
      setUse($('wx-g-sun').querySelector('svg'), sunIcon);
      setText('wx-g-sun-text', sunText); setText('wx-g-sun-sr', sunName + ' ' + sunText);
      setText('wx-g-hl', tempPair(rule ? rule.view : w));
      var wet = rain !== null ? [soonAt === 'now' ? 'Rain' : '~' + soonAt, 'Rain likely ' + (soonAt === 'now' ? 'now' : 'around ' + soonAt) + ', ' + rain + '%']
        : typeof w.humidity === 'number' ? [Math.round(w.humidity) + '%', 'Humidity ' + Math.round(w.humidity) + '%'] : null;
      setHidden('wx-g-wet', !wet);
      if (wet) { setText('wx-g-wet-text', wet[0]); setText('wx-g-wet-sr', wet[1]); }
      return;
    }
    // S23 rule: UV by day, high and low after sunset (tomorrow's until midnight)
    var showUv = !!uv && (!rule || rule.phase === 'day');
    setHidden('wx-now-dot', !showUv);
    if (showUv) {
      setClass($('wx-now-dot'), 'dot ' + uv.cls);
      setText('wx-now-text', 'UV ' + Math.round(w.uv) + ' ' + uv.word);
    } else {
      var pair = tempPair(rule ? rule.view : w);
      setText('wx-now-text', pair && rule && rule.tomorrow ? 'Tmrw ' + pair.replace('  ', ' ') : pair);
    }
    setUse($('wx-sun').querySelector('svg'), sunIcon);
    setText('wx-sun-text', sunName + ' ' + sunText);
  }
  function weatherMessage(title, sub) {
    var msg = $('wx-msg');
    clear(msg);
    msg.appendChild(document.createTextNode(title));
    if (sub) { msg.appendChild(el('span', '', sub)); }
    setHidden(msg, false); setHidden('wx-foot', true);
    $('wx-icon').style.display = 'none'; setText('wx-temp', '');
  }
  function renderWeather(data) {
    var tile = $('t-weather'), w = data.weather, demo = w ? demoWeather() : null, now = serverNow();
    if (demo) { w = demo.w; now = demo.now; }
    setHidden(tile, !data.weather_configured);
    if (!data.weather_configured) { return; }
    setText('wx-place-name', data.place || 'Weather');
    if (!w) {
      if (waiting()) { setTileState('t-weather', 'unreachable'); weatherMessage('Waiting for the Mac', ''); }
      else if (data.weather_error) { setTileState('t-weather', 'unavailable'); weatherMessage('Weather unavailable', 'Retrying in a few minutes'); }
      else { setTileState('t-weather', 'loading'); weatherMessage('Loading weather', ''); }
      return;
    }
    setHidden('wx-msg', true); setHidden('wx-foot', false); $('wx-icon').style.display = '';
    var info = weatherInfo(w.code, w.is_day);
    setUse($('wx-icon'), info.icon);
    setAttr($('wx-icon'), 'class', 'icon wx-icon js-val' + (info.icon === 'i-sun' ? ' is-sun' : info.icon === 'i-moon' ? ' is-moon' : ''));
    setClass(tile, 'tile t-weather' + (info.sky === 'clear' ? '' : ' sky-' + info.sky));
    setText('wx-temp', w.temp === null || w.temp === undefined ? '' : Math.round(w.temp) + '°');
    var age = serverNow() - (w.fetched_at || serverNow());
    setTileState('t-weather', age > 3600 ? 'stale' : 'live');
    renderWeatherDetails(w, now, age);
    var air = demoAir(data.air), aAge = air ? serverNow() - (air.fetched_at || serverNow()) : 0;
    var showAir = !!air && aAge <= 21600;     // older than 6 h: gone, never shown as current
    setHidden('wx-aqi', !showAir);
    if (showAir) {
      setClass($('wx-aqi-dot'), 'dot aqi-' + air.level);
      $('wx-aqi').classList.toggle('is-old', aAge > 3600);
      setText('wx-aqi-text', 'AQI ' + air.aqi + ' ' + air.category + (aAge > 3600 ? ' · ' + ago(aAge) : ''));
      setText('wx-aqi-sr', 'Air quality index ' + air.aqi + ', ' + air.category + (air.pollutant ? ', mostly ' + air.pollutant : '') +
        ' (' + (air.scale === 'NAQI' ? 'India national index' : 'universal index') + ')' + (aAge > 3600 ? ', updated ' + ago(aAge) : ''));
    }
  }

  // ---- Claude usage: one account = the weekly ring; two or more = a bar per window (5-hour first, then weekly) ----
  var usageSig = '';
  // When a window will run out before it resets, at the rate used so far ("Full by Thu 2:40 PM"). Rate = percent at
  // the observation / time gone in the window then; no forecast below 5% or in the first tenth of the window.
  var WIN_S = { five_hour: 5 * 3600, seven_day: 7 * 86400 };
  function fullBy(win, lenS, observedAt) {
    if (!win || !observedAt || win.pct >= 100 || win.pct < 5) { return 0; }
    var gone = lenS - (win.resets_at - observedAt);
    if (gone < lenS * 0.1) { return 0; }
    var t = observedAt + (100 - win.pct) * gone / win.pct;
    return t < win.resets_at - 300 ? t : 0;
  }
  function fullText(t, weekly) {
    var dt = new Date(t * 1000);
    return 'Full by ' + (weekly ? DAYS[dt.getDay()].slice(0, 3) + ' ' : '') + shortTime(dt);
  }
  function renderUsageBars(list) {
    setTileState('t-usage', 'live');
    setHidden('usage-body', true); setHidden('usage-empty', true);
    var now = serverNow(), rows = [], newest = 0, i, k;
    for (i = 0; i < list.length; i++) {
      var wins = [['five_hour', '5-hour'], ['seven_day', 'Weekly']];
      for (k = 0; k < wins.length; k++) {
        var win = list[i][wins[k][0]];
        if (win) {
          var full = fullBy(win, WIN_S[wins[k][0]], list[i].observed_at);
          rows.push({ name: list[i].label + ' · ' + wins[k][1], pct: Math.max(0, Math.min(100, Math.round(win.pct))), left: win.resets_at - now,
            full: full ? fullText(full, wins[k][0] === 'seven_day') : '' });
        }
      }
      if (list[i].observed_at > newest) { newest = list[i].observed_at; }
    }
    var box = $('usage-bars'), sig = '';
    for (i = 0; i < rows.length; i++) { sig += rows[i].name + ';'; }
    if (sig !== usageSig) {
      usageSig = sig;
      clear(box);
      for (i = 0; i < rows.length; i++) {
        var li = el('li', 'ub-row');
        var top = el('div', 'ub-top');
        top.appendChild(el('span', 'ub-name', rows[i].name));
        top.appendChild(el('span', 'ub-pct num', ''));
        li.appendChild(top);
        var track = el('div', 'ub-track'); track.setAttribute('aria-hidden', 'true');
        track.appendChild(el('div', 'ub-fill'));
        li.appendChild(track);
        var leftLine = el('div', 'ub-left num');
        leftLine.appendChild(el('span', 'ub-left-t', ''));
        leftLine.appendChild(el('span', 'ub-full', ''));
        li.appendChild(leftLine);
        box.appendChild(li);
      }
    }
    var items = box.querySelectorAll('.ub-row');
    for (i = 0; i < rows.length && i < items.length; i++) {
      var cls = levelClass(rows[i].pct, 'usage', 'c-good');   // traffic light: green, amber from 75%, red from 90%
      var pctEl = items[i].querySelector('.ub-pct'), fill = items[i].querySelector('.ub-fill');
      setClass(items[i].querySelector('.ub-track'), 'ub-track ' + cls);
      setText(pctEl, rows[i].pct + '%');
      setClass(pctEl, 'ub-pct num ' + cls);
      setClass(fill, 'ub-fill ' + cls);
      fill.style.width = rows[i].pct + '%';
      setText(items[i].querySelector('.ub-left-t'), rows[i].left > 0 ? mins(rows[i].left) + ' left' : 'Resetting');
      setText(items[i].querySelector('.ub-full'), rows[i].full ? ' · ' + rows[i].full : '');
    }
    var age = newest ? now - newest : 0, foot = $('usage-foot');
    setText(foot, age > 7200 ? 'Updated ' + ago(age) : '');
    setClass(foot, 'tile-foot num' + (age > 7200 ? ' is-stale' : ''));
  }
  function renderUsage(data) {
    if (!state.data) {   // loading or never reached: the track only, no empty-state sentence
      setTileState('t-usage', waiting() ? 'unreachable' : 'loading');
      setHidden('usage-body', waiting()); setHidden('usage-empty', !waiting());
      setText('usage-empty', 'Waiting for the Mac'); setText('usage-foot', '');
      return;
    }
    var list = data.usage instanceof Array ? data.usage : data.usage ? [data.usage] : [];
    if (d('demoUsage') === 'high') { list = [{ label: 'Main', observed_at: data.now - 240, seven_day: { pct: 93, resets_at: data.now + 230000 } }]; }
    if (d('demoUsage') === 'accounts') {
      list = [{ label: 'Main', observed_at: data.now - 60, seven_day: { pct: 58, resets_at: data.now + 330000 } },   // on course to run out early
        { label: 'Work', observed_at: data.now - 60, five_hour: { pct: 100, resets_at: data.now + 3000 }, seven_day: { pct: 64, resets_at: data.now + 100000 } }];
    }
    var bars = list.length > 1;
    setHidden('usage-bars', !bars);
    setText('usage-meta', bars ? '' : 'Weekly');
    if (bars) { renderUsageBars(list); return; }
    var u = list[0] || null;
    var win = u && u.seven_day;
    setTileState('t-usage', win ? 'live' : 'empty');
    setHidden('usage-body', !win);
    setHidden('usage-empty', !!win);
    setText('usage-empty', u && u.observed_at ? 'The weekly limit has reset. It shows again after the next reply.'
      : 'Shows after a Claude Code session gets its first reply.');
    var foot = $('usage-foot');
    var age = u && u.observed_at ? serverNow() - u.observed_at : 0;
    var full = age > 7200 || !win ? 0 : fullBy(win, WIN_S.seven_day, u.observed_at);
    setText(foot, age > 7200 ? 'Updated ' + ago(age) : full ? fullText(full, true) : '');
    setClass(foot, 'tile-foot num' + (age > 7200 || full ? ' is-stale' : ''));
    if (!win) { return; }
    var pct = Math.max(0, Math.min(100, Math.round(win.pct)));
    var cls = levelClass(pct, 'usage', 'c-claude');
    setClass($('usage-ring'), 'usage-ring ' + cls);
    setClass($('usage-pct'), 'legend-v num js-val ' + cls);
    setAttr($('usage-arc'), 'stroke-dashoffset', (USAGE_C * (1 - pct / 100)).toFixed(2));
    setText('usage-pct', pct + '%');
    // time left ("3 days 5 hours", not "Sat 6:30 PM")
    var left = Math.max(0, win.resets_at - serverNow());
    var days = Math.floor(left / 86400), hours = Math.floor((left % 86400) / 3600), minutes = Math.floor((left % 3600) / 60);
    function unit(n, one, many) { return n + ' ' + (n === 1 ? one : many); }
    var big, small;
    if (days > 0) { big = unit(days, 'day', 'days'); small = unit(hours, 'hour', 'hours') + ' left'; }
    else if (hours > 0) { big = unit(hours, 'hour', 'hours'); small = minutes + ' min left'; }
    else { big = Math.max(1, minutes) + ' min'; small = 'left'; }
    setText('usage-reset-day', big);
    setText('usage-reset-time', small);
    setAttr($('usage-ring'), 'aria-label', 'Weekly Claude limit ' + pct + ' percent used, resets in ' + big +
      (small === 'left' ? '' : ' ' + small.replace(' left', '')));
  }

  // ---- sessions ----
  var STATE_GLYPH = { working: 'g-dots', waiting: 'g-excl', done: 'g-check', error: 'g-cross', ready: 'g-ring', unknown: 'g-dashed' };
  var ERROR_WORDS = { rate_limit: 'Rate limited', authentication_failed: 'Sign-in failed', billing_error: 'Billing problem',
    invalid_request: 'Request failed', server_error: 'Claude server error', max_output_tokens: 'Reply too long' };
  function demoSessions(now) {
    return [
      { label: 'Theme release 2.4', state: 'waiting', detail: 'needs permission', since: now - 40, account_label: 'Main' },
      { label: 'iPad setup', state: 'working', detail: '', since: now - 1260, account_label: 'Work' },
      { label: 'Budget sheet import', state: 'error', detail: 'rate_limit', since: now - 300 },
      { label: 'Fitness app sync', state: 'done', detail: '', since: now - 2700 },
      { label: 'Notes vault', state: 'unknown', detail: '', since: now - 1900 },
      { label: 'A very long session title that will not fit on one line at all', state: 'ready', detail: '', since: now - 30 },
      { label: 'Docs workspace', state: 'working', detail: '', since: now - 90 },
      { label: 'chart-library', state: 'working', detail: '', since: now - 400 }
    ];
  }
  function sessionSub(r, now) {
    var age = mins(now - r.since);
    if (r.state === 'waiting') { return (r.detail === 'needs permission' ? 'Needs you' : 'Your turn') + ' · ' + age; }
    if (r.state === 'working') { return 'Working · ' + (r.tool ? r.tool + ' · ' : '') + age; }
    if (r.state === 'done') { return 'Done · ' + age + ' ago'; }
    if (r.state === 'error') { return 'Error · ' + (ERROR_WORDS[r.detail] || 'stopped'); }
    if (r.state === 'unknown') { return 'No update for ' + mins(now - (r.last || r.since)); }
    return 'Ready';
  }
  var sessionSig = '', waitSeen = null;   // waitSeen: ids that were waiting at the last render (null = first render)
  function needsYouAlert(rows, demo) {
    var now = {}, fresh = false, i, key;
    for (i = 0; i < rows.length; i++) {
      if (rows[i].state !== 'waiting') { continue; }
      key = rows[i].id || rows[i].label;
      now[key] = 1;
      if (waitSeen && !waitSeen[key]) { fresh = true; }
    }
    waitSeen = now;
    var on = (prefs.alert || 'on') !== 'off';
    if (fresh && on && !demo) { chime(3); announce('A Claude Code session needs you'); }
    setHidden('alert-hint', !(on && !audio && rows.length));
  }
  function renderSessions(data) {
    var list = $('sessions'), now = serverNow(), more = $('sessions-more');
    if (!state.data) {
      sessionSig = '';
      clear(list);
      setHidden(more, true);
      if (waiting()) {
        setTileState('t-sessions', 'unreachable');
        setHidden(list, true); setHidden('sessions-empty', false); setText('sessions-empty', 'Waiting for the Mac');
        return;
      }
      setTileState('t-sessions', 'loading');
      setHidden(list, false); setHidden('sessions-empty', true);
      for (var k = 0; k < 3; k++) {
        var sk = el('li', 'session is-skeleton');
        sk.appendChild(el('span', 'st-dot'));
        var st = el('div', 'session-text');
        var a = el('span', 'skel'), b = el('span', 'skel');
        a.style.width = '60%'; b.style.width = '40%';
        st.appendChild(a); st.appendChild(b); sk.appendChild(st); list.appendChild(sk);
      }
      return;
    }
    var demoRows = d('demoSessions') === 'demo';
    var rows = demoRows ? demoSessions(now) : (data.sessions || []);
    setTileState('t-sessions', rows.length ? 'live' : 'empty');
    setText('sessions-empty', 'No Claude Code sessions right now. Each one shows here as soon as it starts.');
    setHidden('sessions-empty', rows.length > 0);
    setHidden(list, rows.length === 0);
    var sig = '', i, working = 0, waitingN = 0, accts = {}, nAccts = 0;
    for (i = 0; i < rows.length; i++) {
      sig += rows[i].label + '|' + rows[i].state + '|' + rows[i].detail + ';';
      if (rows[i].account_label && !accts[rows[i].account_label]) { accts[rows[i].account_label] = 1; nAccts += 1; }
    }
    if (sig !== sessionSig) {   // rebuild only when the rows change; otherwise just refresh the ages
      sessionSig = sig;
      clear(list);
      for (i = 0; i < rows.length; i++) {
        var kind = STATE_GLYPH[rows[i].state] ? rows[i].state : 'unknown';
        var li = el('li', 'session st-' + kind);
        var dot = el('span', 'st-dot');
        dot.appendChild(svgUse(STATE_GLYPH[kind], 'glyph'));
        li.appendChild(dot);
        var text = el('div', 'session-text');
        text.appendChild(el('div', 'session-name', rows[i].label));
        text.appendChild(el('div', 'session-sub num', ''));
        li.appendChild(text);
        list.appendChild(li);
      }
    }
    var subs = list.querySelectorAll('.session-sub');
    for (i = 0; i < rows.length && i < subs.length; i++) {
      setText(subs[i], (nAccts > 1 && rows[i].account_label ? rows[i].account_label + ' · ' : '') + sessionSub(rows[i], now));
      if (rows[i].state === 'working') { working++; }
      if (rows[i].state === 'waiting') { waitingN++; }
    }
    var parts = [];
    if (working) { parts.push(working + ' working'); }
    if (waitingN) { parts.push(waitingN + (waitingN === 1 ? ' needs you' : ' need you')); }
    if (!parts.length && rows.length) { parts.push(rows.length + (rows.length === 1 ? ' session' : ' sessions')); }
    setText('sessions-meta', parts.join(' · '));
    $('t-sessions').classList.toggle('needs-you', waitingN > 0);
    needsYouAlert(rows, demoRows);
    // tell the reader when rows sit below the fold (the list scrolls inside its tile in landscape only)
    var overflow = !document.body.classList.contains('portrait') && !document.body.classList.contains('narrow') &&
      list.scrollHeight > list.clientHeight + 2;
    setHidden(more, !overflow);
    if (overflow) { setText(more, Math.max(1, rows.length - Math.floor(list.clientHeight / 60)) + ' more · scroll the list'); }
  }

  // ---- GitHub due list (open issues titled "(due YYYY-MM-DD)", within a week) ----
  var DUE_MAX = 50, dueSig = '';   // all of the week's rows; the list shows 2 and scrolls (Rajesh Namase, 2026-12-07)
  var WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  var WEEKDAYS_LONG = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
  function demoDue() {
    // invented sample rows only: this repo is public, so never copy real issue titles, repos or numbers here
    return [{ title: 'Renew the example.com domain', repo: 'notes', number: 101, days: -2 },
      { title: 'Reply to the hosting support ticket', repo: 'website', number: 202, days: 0 },
      { title: 'Back up the photo library to the second drive', repo: 'notes', number: 103, days: 1 },
      { title: 'Update the theme on the staging site', repo: 'website', number: 204, days: 3 },
      { title: 'File the monthly expense report', repo: 'notes', number: 105, days: 6 }];
  }
  function dueWeekday(days, names) {
    var t = new Date(serverNow() * 1000); t.setDate(t.getDate() + days); return names[t.getDay()];
  }
  function dueWhen(days) {
    return days < 0 ? (-days) + ' d late' : days === 0 ? 'Today' : days === 1 ? 'Tmrw' : dueWeekday(days, WEEKDAYS);
  }
  function dueWhenLong(days) {
    return days < 0 ? 'overdue by ' + (-days) + (days === -1 ? ' day' : ' days') : days === 0 ? 'due today' :
      days === 1 ? 'due tomorrow' : 'due ' + dueWeekday(days, WEEKDAYS_LONG);
  }
  var DUE_ROW_PX = 32;   // matches .due-row height in panel.css; the list is two rows tall
  function renderDue(data) {
    var box = $('due'), list = $('due-list'), demo = d('demoDue') === 'demo';
    var rows = demo ? demoDue() : (state.data && data.due) || [];
    if (!rows.length || (!demo && waiting())) { setHidden(box, true); dueSig = ''; return; }
    setHidden(box, false);
    var i, late = 0, today = 0, sig = '';
    for (i = 0; i < rows.length; i++) {
      if (rows[i].days < 0) { late++; } else if (rows[i].days === 0) { today++; }
      if (i < DUE_MAX) { sig += rows[i].title + '|' + rows[i].days + ';'; }
    }
    if (sig !== dueSig) {
      dueSig = sig;
      clear(list);
      for (i = 0; i < rows.length && i < DUE_MAX; i++) {
        var r = rows[i];
        var li = el('li', 'due-row' + (r.days < 0 ? ' is-late' : r.days === 0 ? ' is-today' : ''));
        li.appendChild(el('span', 'due-name', r.title));
        li.appendChild(el('span', 'due-when num', dueWhen(r.days)));
        li.setAttribute('aria-label', r.title + ', ' + dueWhenLong(r.days) + ', ' + r.repo + ' issue ' + r.number);
        list.appendChild(li);
      }
    }
    var meta = [];
    if (late) { meta.push(late + ' late'); }
    if (today) { meta.push(today + ' today'); }
    meta.push(rows.length + ' this week');
    var old = !demo && data.due_state === 'error';
    setText('due-meta', meta.join(' · ') + (old ? ' · not updated' : ''));
    box.classList.toggle('is-old', old);
    dueMore();
  }
  // same cue as the sessions list: how many rows sit below the fold, only while some do; kept current while scrolling
  function dueMore() {
    var list = $('due-list'), n = list.children.length;
    var below = Math.max(0, n - Math.round((list.scrollTop + list.clientHeight) / DUE_ROW_PX));
    setHidden('due-more', below === 0);
    setText('due-more', below + ' more · scroll the list');
  }
  $('due-list').addEventListener('scroll', dueMore, false);

  // ---- Clockify ----
  function demoClockify(data) {
    var now = serverNow(), mode = d('demoClockify');
    if (mode === 'running') { return { state: 'ok', c: { today_s: 15480, month_s: 221400, fetched_at: now, running: { description: 'Desk Panel redesign', project: 'Client work', color: '#4CAF50', start: now - 4360 } }, goals: [{ label: 'Work', hours: 100, month_s: 144000, today_s: 10800, working_days: 22, running: true }] }; }
    if (mode === 'idle') { return { state: 'ok', c: { today_s: 15480, month_s: 221400, fetched_at: now, running: null }, goals: [{ label: 'Work', hours: 100, month_s: 144000, today_s: 17100, working_days: 22, running: false }] }; }
    if (mode === 'off' || mode === 'rejected' || mode === 'error') { return { state: mode, c: null }; }
    if (!state.data) { return { state: waiting() ? 'unreachable' : 'loading', c: null }; }
    return { state: data.clockify_state || 'loading', c: data.clockify, goals: data.clockify_goals || [] };
  }
  var ckSig = '';
  function renderClockify(data) {
    var x = demoClockify(data), c = x.c, setup = $('ck-setup'), tile = $('t-clockify');
    setHidden('ck-body', !c);
    setHidden(setup, !!c);
    if (!c) {
      setTileState('t-clockify', x.state === 'off' ? 'setup' : x.state === 'loading' ? 'loading' : x.state === 'unreachable' ? 'unreachable' : 'unavailable');
      var sig = 'none|' + x.state;
      if (sig !== ckSig) {
        ckSig = sig;
        clear(setup);
        if (x.state === 'loading') {
          var bar = el('span', 'skel'); bar.style.width = '60%'; setup.appendChild(bar);
        } else {
          var title = { off: 'Add your Clockify key', rejected: 'Clockify didn’t accept the key', error: 'Clockify unavailable',
            unreachable: 'Waiting for the Mac' }[x.state] || 'Clockify unavailable';
          var body = { off: 'On the Mac, paste it into clockify_api_key in ~/.config/desk-panel/config.json. It shows here within a minute.',
            rejected: 'Check clockify_api_key in ~/.config/desk-panel/config.json on the Mac.',
            error: 'Retrying every minute.' }[x.state] || '';
          if (x.state === 'unreachable') { setup.appendChild(document.createTextNode(title)); }   // same quiet line as the other tiles
          else { setup.appendChild(el('strong', '', title)); }
          if (body) { setup.appendChild(document.createTextNode(body)); }
        }
        setText('ck-meta', '');
        setClass($('ck-meta'), 'tile-meta');
      }
      tile.classList.remove('is-old');
      return;
    }
    var now = serverNow(), run = c.running, age = Math.max(0, now - c.fetched_at), old = age > STALE_CLOCKIFY_S;
    setTileState('t-clockify', old ? 'stale' : 'live');
    tile.classList.toggle('is-old', old);
    var metaSig = (run ? 'run' : 'idle') + '|' + (old ? 'old' : '') + '|' + (run ? run.project + run.color : '');
    if (metaSig !== ckSig) {   // rebuild the meta and project line only when what they say changes
      ckSig = metaSig;
      var meta = $('ck-meta');
      clear(meta);
      if (run && !old) { setClass(meta, 'tile-meta ck-run'); meta.appendChild(el('span', 'dot')); meta.appendChild(document.createTextNode('Running')); }
      else { setClass(meta, 'tile-meta' + (old ? ' ck-meta-old' : '')); meta.appendChild(document.createTextNode('')); }
      var proj = $('ck-proj');
      clear(proj);
      if (run && run.project) {
        var pd = el('span', 'dot');
        if (/^#[0-9a-fA-F]{3,8}$/.test(run.color)) { pd.style.color = run.color; }
        proj.appendChild(pd); proj.appendChild(document.createTextNode(run.project));
      } else if (!run) { proj.appendChild(document.createTextNode('Start a timer in Clockify and it shows here.')); }
    }
    if (!run || old) { setText($('ck-meta').lastChild, old ? 'Updated ' + ago(age) : 'Not running'); }
    setClass($('ck-elapsed'), 'ck-elapsed num' + (run ? '' : ' is-idle'));
    setText('ck-desc', run ? (run.description || 'No description') : '');
    setText('ck-month-l', MONTHS[new Date().getMonth()]);
    tickClockify();
  }
  function tickClockify() {   // the counting numbers only; stops counting when the data is old or the Mac is not live
    if (!state.data) { return; }
    var x = demoClockify(state.data), c = x.c;
    if (!c) { return; }
    var now = serverNow(), run = c.running, age = Math.max(0, now - c.fetched_at);
    var live = state.conn === 'live' && age <= STALE_CLOCKIFY_S;
    var at = live ? now : c.fetched_at + Math.min(age, STALE_CLOCKIFY_S);
    var extra = run ? Math.max(0, at - c.fetched_at) : 0;
    setText('ck-elapsed', run ? hms(at - run.start) : 'Not tracking');
    setText('ck-today', hm(c.today_s + extra));
    setText('ck-month', hm(c.month_s + extra));
    renderGoal(demoClockify(state.data).goals || [], extra, at);
  }
  // Monthly hour goal: progress, and pace against the share of the month gone (100 h by the 31st = 3.2 h a day)
  function renderGoal(goals, extra, at) {
    var g = goals[0];
    setHidden('ck-goal', !g);
    if (!g) { return; }
    var done = (g.month_s + (g.running ? extra : 0)) / 3600, target = g.hours;
    var now = new Date(at * 1000), start = new Date(now.getFullYear(), now.getMonth(), 1);
    var end = new Date(now.getFullYear(), now.getMonth() + 1, 1);
    var due;
    if (g.working_days) {
      // hours / working_days for each Monday-to-Friday day already over; today counts once it ends, so a
      // morning reads "On pace" and nights and weekends never add to the target
      var perDay = target / g.working_days, today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
      var d = new Date(start.getTime()), n = 0;
      while (d < today) { if (d.getDay() !== 0 && d.getDay() !== 6) { n++; } d.setDate(d.getDate() + 1); }
      due = Math.min(target, perDay * n);
    } else {
      due = target * Math.min(1, (now - start) / (end - start));
    }
    var gap = done - due;
    var cls = gap >= -0.5 ? 'c-good' : gap >= -target * 0.1 ? 'c-warn' : 'c-bad';
    setText('ck-goal-l', g.label);
    setText('ck-goal-v', Math.floor(done) + ' of ' + target + ' h');
    setClass($('ck-goal-track'), 'ub-track ' + cls);
    setClass($('ck-goal-fill'), 'ub-fill ' + cls);
    $('ck-goal-fill').style.width = Math.min(100, done / target * 100).toFixed(1) + '%';
    var pace = done >= target ? 'Goal reached' : Math.abs(gap) < 0.5 ? 'On pace' :
      hoursMins(Math.abs(gap) * 3600) + (gap > 0 ? ' ahead' : ' behind');
    setText('ck-goal-pace', pace);
    setClass($('ck-goal-pace'), 'ck-goal-pace num ' + cls);
    // today on the goal's projects, against its daily share on a working day (100 h / 22 days = 4 h 33 m)
    var todayS = (g.today_s || 0) + (g.running ? extra : 0), dow = now.getDay(), weekday = dow !== 0 && dow !== 6;
    var perDayS = g.working_days ? Math.round(target * 3600 / g.working_days / 60) * 60 : 0, met = false, line;
    if (perDayS && weekday) { met = todayS >= perDayS; line = hm(todayS) + ' of ' + hm(perDayS) + ' today'; }
    else { line = hm(todayS) + ' today' + (perDayS ? ' · weekend' : ''); }
    setText('ck-goal-today', line);
    setClass($('ck-goal-today'), 'ck-goal-today num' + (met ? ' c-good' : ''));
  }

  // ---- Mac ----
  var mac = {};
  function makeMacRing(key, glyph) {
    var wrap = el('div', 'mac-ring');
    wrap.setAttribute('role', 'img');
    var rw = el('div', 'mac-rw c-mac');
    var svg = document.createElementNS(SVGNS, 'svg');
    svg.setAttribute('class', 'ring'); svg.setAttribute('viewBox', '0 0 88 88'); svg.setAttribute('aria-hidden', 'true');
    var track = document.createElementNS(SVGNS, 'circle'), arc = document.createElementNS(SVGNS, 'circle');
    var attrs = { cx: 44, cy: 44, r: 39, 'stroke-width': 8 };
    for (var a in attrs) { if (attrs.hasOwnProperty(a)) { track.setAttribute(a, attrs[a]); arc.setAttribute(a, attrs[a]); } }
    track.setAttribute('class', 'ring-track'); arc.setAttribute('class', 'ring-value');
    arc.setAttribute('transform', 'rotate(-90 44 44)');
    arc.setAttribute('stroke-dasharray', MAC_C.toFixed(2)); arc.setAttribute('stroke-dashoffset', MAC_C.toFixed(2));
    svg.appendChild(track); svg.appendChild(arc);
    rw.appendChild(svg); rw.appendChild(svgUse(glyph, 'glyph'));
    var v = el('div', 'mac-v num js-val', ''), l = el('div', 'mac-l', '');
    wrap.appendChild(rw); wrap.appendChild(v); wrap.appendChild(l);
    $('mac-rings').appendChild(wrap);
    mac[key] = { wrap: wrap, rw: rw, arc: arc, v: v, l: l };
  }
  function setMacRing(r, pct, kind, value, label, phrase, forced) {
    var known = pct !== null && pct !== undefined && !isNaN(pct);
    var cls = forced || (known ? levelClass(pct, kind, 'c-mac') : 'c-mac');
    setClass(r.rw, 'mac-rw ' + cls);
    setAttr(r.arc, 'stroke-dashoffset', (MAC_C * (1 - (known ? Math.max(0, Math.min(100, pct)) : 0) / 100)).toFixed(2));
    setText(r.v, value);
    setText(r.l, label);
    setClass(r.l, 'mac-l' + (cls === 'c-mac' ? '' : ' ' + cls));
    setAttr(r.wrap, 'aria-label', phrase);
  }
  function renderMac(data) {
    if (waiting()) {
      setTileState('t-mac', 'unreachable');
      setHidden('mac-rings', true); setHidden('mac-empty', false); setHidden('net', true);
      setText('mac-empty', 'Waiting for the Mac');
      return;
    }
    var s = data.stats || {}, ready = s.hasOwnProperty('load');
    if (!ready && !state.statsWaitSince) { state.statsWaitSince = nowMs(); }
    if (ready) { state.statsWaitSince = 0; }
    var waitedLong = !ready && nowMs() - state.statsWaitSince > 10000;
    setTileState('t-mac', ready ? 'live' : waitedLong ? 'unavailable' : 'loading');
    setHidden('mac-rings', waitedLong);
    setHidden('mac-empty', !waitedLong);
    setHidden('net', !ready);
    setText('mac-empty', 'Mac stats unavailable. Restart Desk Panel on the Mac.');
    if (!ready) { return; }
    var cpu = s.cpu === null || s.cpu === undefined ? null : Math.round(s.cpu);
    setMacRing(mac.cpu, cpu, 'cpu', cpu === null ? 'n/a' : cpu + '%', 'CPU', cpu === null ? 'CPU not available' : 'CPU ' + cpu + ' percent');
    var memPct = s.mem_used && s.mem_total ? Math.round(100 * s.mem_used / s.mem_total) : null;
    var used = memPct === null ? '' : ', ' + bytes(s.mem_used, 1024) + ' of ' + bytes(s.mem_total, 1024) + ' in use';
    if (typeof s.mem_pressure === 'number') {
      // memory pressure, as Activity Monitor shows it: the kernel's level picks the color and the word, so a busy but
      // healthy Mac reads Normal in green; GB used always looks nearly full because macOS fills spare RAM with cache
      var lvl = s.mem_pressure_level, word = lvl === 4 ? 'Critical' : lvl === 2 ? 'High' : 'Normal';
      setMacRing(mac.mem, s.mem_pressure, 'mem', word, lvl === 4 || lvl === 2 ? 'Memory ' + s.mem_pressure + '%' : 'Memory',
        'Memory pressure ' + word.toLowerCase() + ', ' + s.mem_pressure + ' percent' + used,
        lvl === 4 ? 'c-bad' : lvl === 2 ? 'c-warn' : 'c-mac');
    } else {
      setMacRing(mac.mem, memPct, 'mem', memPct === null ? 'n/a' : Math.round(s.mem_used / 1073741824) + ' of ' + bytes(s.mem_total, 1024),
        memPct >= LEVELS.mem[0] ? 'Memory ' + memPct + '%' : 'Memory',
        memPct === null ? 'Memory not available' : 'Memory ' + memPct + ' percent used' + used);
    }
    var diskPct = s.disk_total ? Math.round(100 * (s.disk_total - s.disk_free) / s.disk_total) : null;
    setMacRing(mac.disk, diskPct, 'disk', diskPct === null ? 'n/a' : bytes(s.disk_free) + ' free',
      diskPct >= LEVELS.disk[0] ? 'Disk ' + diskPct + '%' : 'Disk',
      diskPct === null ? 'Disk not available' : 'Disk ' + diskPct + ' percent used, ' + bytes(s.disk_free) + ' free');
    setText('net-rx', s.net_rx_bps === null || s.net_rx_bps === undefined ? 'n/a' : bytes(s.net_rx_bps) + '/s');
    setText('net-tx', s.net_tx_bps === null || s.net_tx_bps === undefined ? 'n/a' : bytes(s.net_tx_bps) + '/s');
  }

  // ---- banner (built once; one text node updated, so VoiceOver is not flooded) ----
  var bannerText = document.createTextNode('');
  (function () { var b = $('banner'); b.appendChild(el('span', 'banner-dot')); b.appendChild(bannerText); }());
  var lastBannerKind = '';
  function renderBanner() {
    var conn = shownConn(), text = '';
    var at = window.location.hostname ? ' at ' + window.location.hostname : '';   // an address change shows at a glance
    if (conn === 'offline' && !state.everLoaded) { text = 'Can’t reach the Mac' + at + '. Check that it’s awake and Desk Panel is running.'; }
    else if (conn === 'offline') {
      var age = state.lastOk ? ago((nowMs() - state.lastOk) / 1000) : '2 min ago';
      text = 'Can’t reach the Mac' + at + ' · Retrying · Last update ' + age + (state.failures >= 10 ? ' · Is the Mac awake?' : '');
    } else if (conn === 'error') { text = 'The Mac answered with an error · Retrying'; }
    else if (conn === 'auth') { text = 'The Mac rejected the panel key · Settings › Change panel key'; }
    if (bannerText.nodeValue !== text) { bannerText.nodeValue = text; }
    $('banner').classList.toggle('is-on', !!text);
    var kind = text ? conn : '';
    if (kind !== lastBannerKind) {   // announce each change of kind, and the recovery
      if (kind) { announce(text.split(' · ')[0]); } else if (lastBannerKind) { announce('Connected to the Mac again'); }
      lastBannerKind = kind;
    }
  }

  // ---- whole render ----
  function render() {
    applyClasses();
    renderClock(true);
    renderTimerPill();
    renderBanner();
    var data = state.data || { now: serverNow(), weather_configured: true, place: '' };
    renderWeather(data); renderUsage(data); renderDue(data); renderSessions(data); renderClockify(data); renderMac(data);
  }

  // ---- polling ----
  function request(key, done) {
    var xhr = new XMLHttpRequest();
    xhr.open('GET', '/api/data', true);
    xhr.timeout = 4000;
    xhr.setRequestHeader('X-Panel-Key', key);
    xhr.onload = function () {
      var data = null;
      if (xhr.status === 200) { try { data = JSON.parse(xhr.responseText); } catch (e) { data = null; } }
      done(xhr.status === 200 ? (data ? 'ok' : 'error') : xhr.status === 401 ? 'auth' : 'error', data);
    };
    xhr.onerror = function () { done('offline', null); };
    xhr.ontimeout = xhr.onerror;
    xhr.send();
  }
  function schedule(ms) { if (state.pollTimer) { clearTimeout(state.pollTimer); } state.pollTimer = setTimeout(poll, ms); }

  // ---- offline copy (Application Cache): the page opens from the iPad's own copy even while the Mac is off ----
  // A cached page loads the OLD files first; new files arrive in the background and fire updateready, then we swap
  // and reload once (never under an open sheet). Browsers without Application Cache (Chrome, Brave) keep the old path.
  var appCache = window.applicationCache;
  function cacheActive() { return !!(appCache && appCache.status !== 0); }   // 0 = UNCACHED: page not from a cache
  function reloadWhenFree() { if (openSheetEl) { state.reloadPending = true; } else { window.location.reload(); } }
  if (appCache && appCache.addEventListener) {
    appCache.addEventListener('updateready', function () {
      try { appCache.swapCache(); } catch (e) { /* nothing to swap: the reload still fetches the newest copy */ }
      reloadWhenFree();
    }, false);
  }
  function askForNewFiles() {
    if (state.cacheAskedAt && nowMs() - state.cacheAskedAt < 60000) { return; }   // one check a minute at most
    state.cacheAskedAt = nowMs();
    try { appCache.update(); } catch (e) { reloadWhenFree(); }   // update() throws when no cache exists yet
  }

  function accept(data) {
    state.data = data; state.lastOk = nowMs(); state.everLoaded = true; state.failures = 0; state.conn = 'live';
    state.authDismissed = false;
    state.skew = data.now * 1000 - nowMs();
    if (!state.webVersion) { state.webVersion = data.web_version; }
  }
  function poll() {
    if (document.hidden) { return; }   // resumes on visibilitychange
    // no stored key is fine: a trusted device (its address is in trusted_ips on the Mac) is answered without one,
    // and the key sheet opens only if the Mac says no
    var key = storeGet(STORE.key) || '';
    request(key, function (result, data) {
      if (result === 'ok') {
        if (state.reloadPending && !openSheetEl) { window.location.reload(); return; }
        // new page files on the Mac: reload once, but never under an open sheet (timers survive: they are stored).
        // From the offline copy, a plain reload would show the old copy again: ask for the new files instead and
        // reload when they have arrived (updateready above).
        if (state.webVersion && data.web_version && data.web_version !== state.webVersion && !openSheetEl) {
          if (cacheActive()) { askForNewFiles(); } else { window.location.reload(); return; }
        }
        accept(data);
        render(); schedule(POLL_MS);
      } else if (result === 'auth') {
        // keep trying: the key may be fixed on the Mac; never sit on old data that looks live
        state.conn = 'auth'; state.failures += 1;
        render();
        if (!state.authDismissed && !(openSheetEl && openSheetEl.id === 'login')) {
          showLogin(false, key ? 'That key didn’t match. Check it on the Mac and type it again.' : '');
        }
        schedule(POLL_MS * 4);
      } else {
        state.failures += 1; state.conn = result; render();
        schedule(state.failures > 10 ? POLL_MS * 4 : POLL_MS * 2);
      }
    });
  }

  // ---- sheets: fade, focus trap, return focus ----
  var openSheetEl = null, sheetReturn = null;
  var SHEET_OPENER = { timers: 'timers-open', settings: 'settings-open', login: 'settings-open' };
  function focusables(root) {
    var all = root.querySelectorAll('button, input, [tabindex="0"]'), out = [];
    for (var i = 0; i < all.length; i++) { if (!all[i].disabled && all[i].offsetParent !== null && all[i].getAttribute('tabindex') !== '-1') { out.push(all[i]); } }
    return out;
  }
  function openSheet(id, focusId) {
    if (openSheetEl && openSheetEl.id !== id) {   // switching sheets keeps the first opener
      var keep = sheetReturn; closeSheet(true); sheetReturn = keep;
    } else if (!openSheetEl) { sheetReturn = document.activeElement; }
    var s = $(id);
    openSheetEl = s;
    s.hidden = false;
    var groups = s.querySelectorAll('.segmented');
    for (var i = 0; i < groups.length; i++) { placeThumb(groups[i], false); }
    $('board').setAttribute('aria-hidden', 'true');
    setTimeout(function () { s.classList.add('is-open'); }, 20);
    setTimeout(function () { var f = $(focusId); if (f) { f.focus(); } }, 60);
  }
  function closeSheet(switching) {
    var s = openSheetEl;
    if (!s) { return; }
    openSheetEl = null;
    if (s.id === 'timers' && timers.tm.doneAt) { clearDone(); renderTimers(); }   // every way out acknowledges "Timer done"
    s.classList.remove('is-open');
    $('board').removeAttribute('aria-hidden');
    setTimeout(function () { if (openSheetEl !== s) { s.hidden = true; } }, 160);
    if (switching) { return; }
    var target = sheetReturn;
    sheetReturn = null;
    if (!target || target === document.body || target.offsetParent === null || s.contains(target)) { target = $(SHEET_OPENER[s.id]); }
    if (target && target.focus) { target.focus(); }
  }
  document.addEventListener('keydown', function (ev) {
    if (ev.keyCode === 9) { document.body.classList.add('kbd'); }
    if (!openSheetEl) { return; }
    if (ev.keyCode === 27 && (openSheetEl.id !== 'login' || state.everLoaded)) { if (openSheetEl.id === 'login') { state.authDismissed = true; } closeSheet(); return; }
    if (ev.keyCode === 9) {
      var f = focusables(openSheetEl);
      if (!f.length) { return; }
      var first = f[0], last = f[f.length - 1];
      if (ev.shiftKey && (document.activeElement === first || !openSheetEl.contains(document.activeElement))) { last.focus(); ev.preventDefault(); }
      else if (!ev.shiftKey && (document.activeElement === last || !openSheetEl.contains(document.activeElement))) { first.focus(); ev.preventDefault(); }
    }
  });
  function noKbd() { document.body.classList.remove('kbd'); }
  document.addEventListener('mousedown', noKbd, true);
  document.addEventListener('touchstart', noKbd, true);
  function backdropClose(id, allowed) {
    $(id).addEventListener('click', function (ev) {
      if (ev.target === this && allowed()) { if (id === 'login') { state.authDismissed = true; } closeSheet(); }
    });
  }

  // ---- login ----
  function loginError(message) {   // clear first, so the same message twice is announced twice
    setText('login-error', '');
    if (message) { setTimeout(function () { setText('login-error', message); }, 50); }
  }
  function showLogin(fromSettings, message) {
    var input = $('login-key');
    var alreadyOpen = openSheetEl && openSheetEl.id === 'login';
    if (fromSettings) { input.value = ''; }
    else if (!input.value) { input.value = storeGet(STORE.key) || ''; }
    loginError(message || '');
    setHidden('login-cancel', !state.everLoaded);
    if (!alreadyOpen) { openSheet('login', 'login-key'); }
  }
  $('login').addEventListener('submit', function (ev) {
    ev.preventDefault();
    var btn = $('login-submit');
    if (btn.getAttribute('aria-busy') === 'true') { return; }
    var key = $('login-key').value.replace(/\s+/g, '').toLowerCase();   // keys are lowercase hex
    if (!key) { loginError('Type the panel key first.'); $('login-key').focus(); return; }
    loginError('');
    btn.setAttribute('aria-busy', 'true'); setText(btn, 'Connecting…');
    request(key, function (result, data) {
      btn.setAttribute('aria-busy', 'false'); setText(btn, 'Connect');
      if (result === 'ok') {
        storeSet(STORE.key, key);
        closeSheet(true);
        setTimeout(function () { $('settings-open').focus(); }, 200);
        accept(data);
        render(); schedule(POLL_MS);
      } else if (result === 'auth') {
        loginError('That key didn’t match. Check it on the Mac and type it again.'); $('login-key').focus();
      } else if (result === 'error') {
        loginError('The Mac answered with an error. Try again in a minute, or restart Desk Panel on the Mac.');
      } else {
        loginError('Can’t reach the Mac. Check that it’s awake and on the same Wi-Fi.');
      }
    });
  });
  $('login-cancel').addEventListener('click', function () { state.authDismissed = true; closeSheet(); });
  backdropClose('login', function () { return state.everLoaded; });

  // ---- segmented controls ----
  function placeThumb(group, animate) {
    var thumb = group.querySelector('.seg-thumb'), btns = group.querySelectorAll('.seg-btn');
    if (!thumb || !btns.length || !btns[0].offsetWidth) { return; }
    var idx = 0;
    for (var i = 0; i < btns.length; i++) {
      if (btns[i].getAttribute('aria-selected') === 'true' || btns[i].getAttribute('aria-checked') === 'true') { idx = i; }
    }
    thumb.classList.toggle('is-anim', !!animate && !window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    thumb.style.width = btns[0].offsetWidth + 'px';
    var x = btns[idx].offsetLeft - btns[0].offsetLeft;
    thumb.style.webkitTransform = 'translateX(' + x + 'px)';
    thumb.style.transform = 'translateX(' + x + 'px)';
  }

  // ---- settings ----
  function syncSettings(animate) {
    var night = (state.data && state.data.night) || [22, 7];
    setText('set-night-l', 'At night, ' + hourLabel(night[0]) + ' to ' + hourLabel(night[1]));
    var groups = document.querySelectorAll('#settings [data-setting]');
    var values = { theme: prefs.theme || 'dark', night: prefs.night || 'dim', clock: clock24() ? '24' : '12', alert: prefs.alert || 'on' };
    for (var i = 0; i < groups.length; i++) {
      var btns = groups[i].querySelectorAll('.seg-btn');
      for (var j = 0; j < btns.length; j++) {
        var sel = btns[j].getAttribute('data-value') === values[groups[i].getAttribute('data-setting')];
        setAttr(btns[j], 'aria-checked', sel ? 'true' : 'false');
        setAttr(btns[j], 'tabindex', sel ? '0' : '-1');
      }
      placeThumb(groups[i], animate);
    }
  }
  function choose(btn) {
    prefs[btn.parentNode.getAttribute('data-setting')] = btn.getAttribute('data-value');
    storeSet(STORE.prefs, JSON.stringify(prefs));
    syncSettings(true);
    render();
  }
  $('settings-open').addEventListener('click', function () {
    syncSettings(false);
    openSheet('settings', 'settings-title');
  });
  $('settings-done').addEventListener('click', function () { closeSheet(); });
  $('settings-key').addEventListener('click', function () { showLogin(true, ''); });
  backdropClose('settings', function () { return true; });
  var settingBtns = document.querySelectorAll('#settings [data-setting] .seg-btn');
  for (var sb = 0; sb < settingBtns.length; sb++) {
    settingBtns[sb].addEventListener('click', function () { choose(this); });
    settingBtns[sb].addEventListener('keydown', function (ev) {   // radio group: arrows move and select
      if (ev.keyCode < 37 || ev.keyCode > 40) { return; }
      var sibs = this.parentNode.querySelectorAll('.seg-btn'), i = 0;
      for (var k = 0; k < sibs.length; k++) { if (sibs[k] === this) { i = k; } }
      var next = sibs[(i + (ev.keyCode === 39 || ev.keyCode === 40 ? 1 : sibs.length - 1)) % sibs.length];
      choose(next); next.focus(); ev.preventDefault();
    });
  }

  // ---- sound (Safari 12 needs webkitAudioContext, unlocked by a tap) ----
  var audio = null;
  function unlockAudio() {
    if (audio) { return; }
    var Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) { return; }
    try {
      audio = new Ctx();
      var src = audio.createBufferSource();
      src.buffer = audio.createBuffer(1, 1, 22050);
      src.connect(audio.destination);
      src.start(0);
      setHidden('alert-hint', true);
    } catch (e) { audio = null; }
  }
  document.addEventListener('touchend', unlockAudio, false);
  document.addEventListener('click', unlockAudio, false);
  function chime(count) {
    if (!audio) { return; }
    try {
      var notes = [880, 1108.73, 1318.51];
      for (var i = 0; i < (count || 6); i++) {
        var osc = audio.createOscillator(), gain = audio.createGain(), at = audio.currentTime + i * 0.18;
        osc.type = 'sine'; osc.frequency.value = notes[i % 3];
        gain.gain.setValueAtTime(0.0001, at);
        gain.gain.exponentialRampToValueAtTime(0.25, at + 0.015);
        gain.gain.exponentialRampToValueAtTime(0.0001, at + 0.4);
        osc.connect(gain); gain.connect(audio.destination);
        osc.start(at); osc.stop(at + 0.45);
      }
    } catch (e) { /* ignore */ }
  }
  function announce(text) { setText('announce', ''); setTimeout(function () { setText('announce', text); }, 50); }

  // ---- timers (stored as deadlines, so a reload or sleep keeps them right) ----
  // tm.touched: started since the last reset or preset, so a paused countdown reads Resume even after +1 min
  var timers = {
    sw: { running: false, startedAt: 0, accumulated: 0 },
    tm: { running: false, durationMs: 5 * 60000, endsAt: 0, remainingMs: 5 * 60000, doneAt: 0, touched: false },
    fc: { running: false, phase: 'focus', round: 1, endsAt: 0, remainingMs: 25 * 60000, focusMin: 25, breakMin: 5 }
  };
  (function loadTimers() {
    var saved = readJson(STORE.timers, null);
    if (!saved) { return; }
    for (var k in timers) {
      if (timers.hasOwnProperty(k) && saved[k]) {
        for (var f in timers[k]) { if (timers[k].hasOwnProperty(f) && saved[k].hasOwnProperty(f)) { timers[k][f] = saved[k][f]; } }
      }
    }
  }());
  function saveTimers() { storeSet(STORE.timers, JSON.stringify(timers)); }
  function stopwatchMs() { var sw = timers.sw; return sw.accumulated + (sw.running ? nowMs() - sw.startedAt : 0); }
  function remaining(t) { return t.running ? t.endsAt - nowMs() : t.remainingMs; }
  function focusLength(fc) { return (fc.phase === 'focus' ? fc.focusMin : fc.breakMin) * 60000; }
  var chimeCount = 0, chimeNext = 0;

  function setRound(id, running, idleText) { var b = $(id); setText(b, running ? 'Pause' : idleText); b.classList.toggle('is-pause', running); }
  function setReset(id, enabled) { setAttr($(id), 'aria-disabled', enabled ? 'false' : 'true'); }

  function tickTimers() {
    var tm = timers.tm, fc = timers.fc;
    if (tm.running && remaining(tm) <= 0) {
      tm.running = false; tm.remainingMs = 0; tm.doneAt = nowMs(); saveTimers();
      chimeCount = 0; chimeNext = 0;
      announce('Timer done');
      selectTab('timer');
      // show it over Settings too; never over the key sheet
      if (!openSheetEl || openSheetEl.id === 'settings') { openSheet('timers', 'tm-start'); }
      else if (openSheetEl.id === 'timers') { renderTimers(); }
    }
    if (tm.doneAt && chimeCount < 3 && nowMs() >= chimeNext) { chime(); chimeCount++; chimeNext = nowMs() + 30000; }
    if (fc.running && remaining(fc) <= 0) {
      var wasFocus = fc.phase === 'focus';
      fc.phase = wasFocus ? 'break' : 'focus';
      if (!wasFocus) { fc.round += 1; }
      fc.remainingMs = focusLength(fc); fc.endsAt = nowMs() + fc.remainingMs; saveTimers();
      chime(); announce(wasFocus ? 'Focus done. Take a break.' : 'Break over. Back to focus.');
    }
  }
  function renderTimers() {
    var sw = timers.sw, tm = timers.tm, fc = timers.fc;
    setText('sw-display', clockMs(stopwatchMs(), true));
    setRound('sw-start', sw.running, sw.accumulated > 0 ? 'Resume' : 'Start');
    setReset('sw-reset', sw.running || sw.accumulated > 0);

    var done = !!tm.doneAt;
    setText('tm-display', done ? '0:00' : clockMs(remaining(tm), false));
    $('tm-display').classList.toggle('is-done', done);
    setText('tm-phase', done ? 'Timer done' : tm.running ? 'Presets work when the timer is stopped' : ' ');
    if (done) { setText('tm-start', 'OK'); $('tm-start').classList.remove('is-pause'); }
    else { setRound('tm-start', tm.running, tm.touched ? 'Resume' : 'Start'); }
    setReset('tm-reset', done || tm.running || tm.touched || tm.remainingMs !== tm.durationMs);
    var chips = document.querySelectorAll('#tm-chips .chip');
    for (var i = 0; i < chips.length; i++) {
      var m = chips[i].getAttribute('data-min');
      if (m) { setAttr(chips[i], 'aria-pressed', parseInt(m, 10) * 60000 === tm.durationMs ? 'true' : 'false'); }
      // presets never wipe a running countdown; +1 min works while running but not on a finished timer
      setAttr(chips[i], 'aria-disabled', (m ? tm.running : done) ? 'true' : 'false');
    }

    setText('fc-display', clockMs(remaining(fc), false));
    setText('fc-phase', (fc.phase === 'focus' ? 'Focus' : 'Break') + ', round ' + fc.round);
    setRound('fc-start', fc.running, fc.remainingMs < focusLength(fc) ? 'Resume' : 'Start');
    setHidden('fc-reset', !(fc.round > 1 || fc.phase !== 'focus' || fc.running || fc.remainingMs < focusLength(fc)));
    renderTimerPill();
  }
  function renderTimerPill() {
    var tm = timers.tm, fc = timers.fc, sw = timers.sw, pill = $('timer-pill'), text = '';
    if (tm.doneAt) { text = 'Timer done'; }
    else if (tm.running) { text = 'Timer ' + clockMs(remaining(tm), false); }
    else if (fc.running) { text = (fc.phase === 'focus' ? 'Focus ' : 'Break ') + clockMs(remaining(fc), false); }
    else if (sw.running) { text = 'Stopwatch ' + clockMs(stopwatchMs(), false); }
    setHidden(pill, !text);
    setHidden('clock-hint', !!text);
    pill.classList.toggle('is-done', !!tm.doneAt);
    if (text) {
      if (!pill.firstChild) { pill.appendChild(svgUse('i-timer', 'icon')); pill.appendChild(document.createTextNode('')); }
      if (pill.lastChild.nodeValue !== text) { pill.lastChild.nodeValue = text; }
    }
    setAttr($('timers-open'), 'aria-label', text ? 'Timers. ' + text.replace(/^(Timer|Focus|Break|Stopwatch) /, '$1, ') : 'Timers');
  }
  function clearDone() { var tm = timers.tm; tm.doneAt = 0; tm.touched = false; tm.remainingMs = tm.durationMs; saveTimers(); }

  function on(id, fn) { $(id).addEventListener('click', fn); }
  on('sw-start', function () {
    var sw = timers.sw;
    if (sw.running) { sw.accumulated += nowMs() - sw.startedAt; sw.running = false; } else { sw.startedAt = nowMs(); sw.running = true; }
    saveTimers(); renderTimers();
  });
  on('sw-reset', function () { timers.sw = { running: false, startedAt: 0, accumulated: 0 }; saveTimers(); renderTimers(); });
  var presetBtns = document.querySelectorAll('#tm-chips [data-min]');
  for (var p = 0; p < presetBtns.length; p++) {
    presetBtns[p].addEventListener('click', function () {
      var tm = timers.tm;
      if (tm.running) { return; }
      tm.durationMs = parseInt(this.getAttribute('data-min'), 10) * 60000; tm.remainingMs = tm.durationMs;
      tm.doneAt = 0; tm.touched = false;
      saveTimers(); renderTimers();
    });
  }
  on('tm-plus', function () {   // adds to this countdown only; Reset returns to the chosen preset
    var tm = timers.tm;
    if (tm.doneAt) { return; }
    if (tm.running) { tm.endsAt += 60000; } else { tm.remainingMs += 60000; }
    saveTimers(); renderTimers();
  });
  on('tm-start', function () {
    var tm = timers.tm;
    if (tm.doneAt) { clearDone(); }
    else if (tm.running) { tm.remainingMs = Math.max(0, tm.endsAt - nowMs()); tm.running = false; }
    else { tm.endsAt = nowMs() + tm.remainingMs; tm.running = true; tm.touched = true; }
    saveTimers(); renderTimers();
  });
  on('tm-reset', function () {
    var tm = timers.tm;
    tm.running = false; tm.doneAt = 0; tm.touched = false; tm.remainingMs = tm.durationMs;
    saveTimers(); renderTimers();
  });
  on('fc-start', function () {
    var fc = timers.fc;
    if (fc.running) { fc.remainingMs = Math.max(0, fc.endsAt - nowMs()); fc.running = false; } else { fc.endsAt = nowMs() + fc.remainingMs; fc.running = true; }
    saveTimers(); renderTimers();
  });
  on('fc-skip', function () {
    var fc = timers.fc;
    if (fc.phase === 'break') { fc.round += 1; }
    fc.phase = fc.phase === 'focus' ? 'break' : 'focus';
    fc.remainingMs = focusLength(fc); fc.endsAt = nowMs() + fc.remainingMs;
    saveTimers(); renderTimers();
  });
  on('fc-reset', function () {
    var fc = timers.fc;
    fc.running = false; fc.phase = 'focus'; fc.round = 1; fc.remainingMs = focusLength(fc);
    saveTimers(); renderTimers(); $('fc-start').focus();
  });

  // timer tabs
  var TAB_ORDER = ['stopwatch', 'timer', 'focus'];
  function selectTab(name, animate) {
    for (var i = 0; i < TAB_ORDER.length; i++) {
      var sel = TAB_ORDER[i] === name, btn = $('tab-' + TAB_ORDER[i]);
      setAttr(btn, 'aria-selected', sel ? 'true' : 'false');
      setAttr(btn, 'tabindex', sel ? '0' : '-1');
      setHidden('panel-' + TAB_ORDER[i], !sel);
    }
    storeSet(STORE.tab, name);
    placeThumb($('timer-tabs'), animate);
  }
  for (var t = 0; t < TAB_ORDER.length; t++) {
    $('tab-' + TAB_ORDER[t]).addEventListener('click', function () { selectTab(this.getAttribute('data-tab'), true); });
    $('tab-' + TAB_ORDER[t]).addEventListener('keydown', function (ev) {
      if (ev.keyCode !== 39 && ev.keyCode !== 37) { return; }
      var i = TAB_ORDER.indexOf(this.getAttribute('data-tab'));
      var next = TAB_ORDER[(i + (ev.keyCode === 39 ? 1 : TAB_ORDER.length - 1)) % TAB_ORDER.length];
      selectTab(next, true); $('tab-' + next).focus(); ev.preventDefault();
    });
  }
  on('timers-open', function () {
    if (timers.tm.doneAt || timers.tm.running) { selectTab('timer'); }
    else if (timers.fc.running) { selectTab('focus'); }
    else if (timers.sw.running) { selectTab('stopwatch'); }
    renderTimers();
    openSheet('timers', 'timers-title');
  });
  on('timers-done', function () { closeSheet(); });
  backdropClose('timers', function () { return true; });

  // ---- API for the Design control (/?design=1) ----
  window.DeskPanel = {
    defaults: DESIGN_DEFAULTS,
    get: function (key) { return d(key); },
    set: function (key, value) { design[key] = value; storeSet(STORE.design, JSON.stringify(design)); sessionSig = ''; ckSig = ''; render(); },
    reset: function () { design = {}; storeSet(STORE.design, '{}'); sessionSig = ''; ckSig = ''; render(); },
    getPref: function (key, fallback) { return prefs[key] || fallback; },
    setPref: function (key, value) { prefs[key] = value; storeSet(STORE.prefs, JSON.stringify(prefs)); render(); },
    render: render
  };
  if (DESIGN_MODE) {
    var css = document.createElement('link');
    css.rel = 'stylesheet'; css.href = 'design.css';
    document.head.appendChild(css);
    var js = document.createElement('script');
    js.src = 'design.js';
    document.body.appendChild(js);
  }

  // ---- start ----
  makeMacRing('cpu', 'g-cpu');
  makeMacRing('mem', 'g-memory');
  makeMacRing('disk', 'g-disk');
  setVh();
  window.addEventListener('resize', function () { setVh(); render(); });
  window.addEventListener('orientationchange', function () { setTimeout(function () { setVh(); render(); }, 300); });
  selectTab(storeGet(STORE.tab) || 'timer', false);
  render();
  renderTimers();
  setInterval(function () {   // the tick: only what counts; the timers sheet renders in full only while it is open
    if (document.hidden) { return; }
    renderClock(false);
    tickTimers();
    if (openSheetEl && openSheetEl.id === 'timers') { renderTimers(); } else { renderTimerPill(); }
    if (state.conn === 'live') { tickClockify(); }
  }, 250);
  setInterval(function () { if (!document.hidden) { render(); } }, 30000);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) { render(); renderTimers(); poll(); } });
  window.addEventListener('pageshow', function () { renderClock(true); renderTimers(); });
  poll();
}());
