/* Design control for Desk Panel, loaded only at /?design=1. ES5 (it must run on the iPad's Safari 12 too).
   Follows the estate switcher rule: floating panel bottom right, rows sorted under folding headings in page order,
   row names scroll to their block, choices persist, "Copy choices" is the record of the owner's picks. */
(function () {
  'use strict';
  var API = window.DeskPanel;
  if (!API) { return; }
  var BUILD = 'Desk Panel weather details, 2026-12-02';
  var FOLD_KEY = 'deskPanelDesignFold';

  var SECTIONS = [
    { title: 'Clock', rows: [
      { key: 'clockWeight', name: 'Numeral weight', target: 't-clock', opts: [['semibold', 'Semibold'], ['light', 'Light']] },
      { key: 'seconds', name: 'Seconds', target: 't-clock', opts: [['hide', 'Hide'], ['show', 'Show']] }
    ] },
    { title: 'Weather', rows: [
      { key: 'weather', name: 'Tile fill', target: 't-weather', opts: [['sky', 'Sky gradient'], ['plain', 'Plain tile']] },
      { key: 'weatherDetail', name: 'Details', target: 't-weather', opts: [['now', 'Phone rule (what matters now)'], ['all', 'Everything at once']] },
      { key: 'weatherIcon', name: 'Icon', target: 't-weather', opts: [['color', 'Yellow sun'], ['white', 'White outline']] },
      { key: 'demoWeather', name: 'Time (sample)', target: 't-weather', opts: [['live', 'Live'], ['day', 'Day'], ['evening', 'Evening'], ['night', 'After midnight'], ['rain', 'Rain']] },
      { key: 'demoAqi', name: 'AQI (sample)', target: 't-weather', opts: [['live', 'Live'], ['good', 'Good'], ['poor', 'Poor'], ['severe', 'Severe']] }
    ] },
    { title: 'Theme', rows: [
      { pref: 'theme', fallback: 'dark', name: 'Appearance', target: 'board', opts: [['dark', 'Dark'], ['light', 'Light']] },
      { pref: 'night', fallback: 'dim', name: 'Night style', target: 'board', opts: [['off', 'Same'], ['dim', 'Dim'], ['red', 'Red']] },
      { key: 'previewNight', name: 'Preview night', target: 'board', opts: [['off', 'Off'], ['on', 'On']] }
    ] },
    { title: 'States (sample data)', rows: [
      { key: 'demoSessions', name: 'Sessions', target: 't-sessions', opts: [['live', 'Live'], ['demo', 'All states']] },
      { key: 'demoUsage', name: 'Usage', target: 't-usage', opts: [['live', 'Live'], ['high', 'Near limit'], ['accounts', 'Two accounts']] },
      { key: 'demoDue', name: 'Due (GitHub)', target: 't-sessions', opts: [['live', 'Live'], ['demo', 'Sample']] },
      { key: 'demoClockify', name: 'Clockify', target: 't-clockify', opts: [['live', 'Live'], ['running', 'Running'], ['idle', 'Not running'], ['off', 'No key'], ['rejected', 'Key rejected']] },
      { key: 'demoConnection', name: 'Connection', target: 'board', opts: [['live', 'Live'], ['offline', 'Offline'], ['error', 'Mac error']] }
    ] },
    { title: 'Page', rows: [
      { key: 'frame', name: 'Frame', target: 'board', opts: [['auto', 'Window'], ['landscape', 'iPad landscape'], ['portrait', 'iPad portrait']] }
    ] }
  ];

  var folds = {};
  try { folds = JSON.parse(window.localStorage.getItem(FOLD_KEY)) || {}; } catch (e) { folds = {}; }
  function saveFolds() { try { window.localStorage.setItem(FOLD_KEY, JSON.stringify(folds)); } catch (e) { /* ignore */ } }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) { n.className = cls; }
    if (text !== undefined) { n.textContent = text; }
    return n;
  }
  function current(row) { return row.pref ? API.getPref(row.pref, row.fallback) : API.get(row.key); }
  function choose(row, value) {
    if (row.pref) { API.setPref(row.pref, value); } else { API.set(row.key, value); }
    refresh();
  }

  function flash(id) {
    var target = document.getElementById(id);
    if (!target) { return; }
    if (target.scrollIntoView) { target.scrollIntoView({ block: 'center', behavior: 'smooth' }); }
    target.classList.add('dc-flash');
    setTimeout(function () { target.classList.remove('dc-flash'); }, 1400);
  }

  // ---- build the panel ----
  var panel = el('aside', 'dc');
  panel.setAttribute('aria-label', 'Design control');
  var head = el('div', 'dc-head');
  head.appendChild(el('p', 'dc-title', 'Design control'));
  var toggle = el('button', 'dc-toggle', 'Hide');
  toggle.type = 'button';
  head.appendChild(toggle);
  panel.appendChild(head);

  var body = el('div', 'dc-body');
  var find = el('input', 'dc-find');
  find.type = 'search';
  find.placeholder = 'Find a setting';
  find.setAttribute('aria-label', 'Find a setting');
  body.appendChild(find);

  var rowEls = [];
  for (var s = 0; s < SECTIONS.length; s++) {
    (function (section) {
      var wrap = el('section', 'dc-section');
      var h = el('button', 'dc-h', section.title);
      h.type = 'button';
      var list = el('div', 'dc-rows');
      h.setAttribute('aria-expanded', folds[section.title] ? 'false' : 'true');
      list.hidden = !!folds[section.title];
      h.addEventListener('click', function () {
        folds[section.title] = !folds[section.title];
        h.setAttribute('aria-expanded', folds[section.title] ? 'false' : 'true');
        list.hidden = !!folds[section.title];
        saveFolds();
      });
      wrap.appendChild(h);
      for (var r = 0; r < section.rows.length; r++) {
        (function (row) {
          var line = el('div', 'dc-row');
          var name = el('button', 'dc-name', row.name);
          name.type = 'button';
          name.title = 'Show this block';
          name.addEventListener('click', function () { flash(row.target); });
          line.appendChild(name);
          var opts = el('div', 'dc-opts');
          var btns = [];
          for (var o = 0; o < row.opts.length; o++) {
            (function (opt) {
              var b = el('button', 'dc-opt', opt[1]);
              b.type = 'button';
              b.setAttribute('data-value', opt[0]);
              b.addEventListener('click', function () { choose(row, opt[0]); });
              opts.appendChild(b);
              btns.push(b);
            }(row.opts[o]));
          }
          line.appendChild(opts);
          list.appendChild(line);
          rowEls.push({ row: row, line: line, btns: btns, section: wrap });
        }(section.rows[r]));
      }
      wrap.appendChild(list);
      body.appendChild(wrap);
    }(SECTIONS[s]));
  }

  var copy = el('button', 'dc-copy', 'Copy choices');
  copy.type = 'button';
  var out = el('textarea', 'dc-out');
  out.readOnly = true;
  out.hidden = true;
  out.setAttribute('aria-label', 'Your choices as text');
  body.appendChild(copy);
  body.appendChild(out);

  var about = el('details', 'dc-about');
  about.appendChild(el('summary', '', 'About this version'));
  about.appendChild(el('p', '', 'Decided: iPadOS widget look, system font, dark base with lighter tiles, rings or bars ' +
    'printing their number, Clock-app round buttons, red night mode. Open: the rows above. Data is live from the Mac; ' +
    'the States rows swap in sample data so every state can be judged. ' + BUILD + '.'));
  body.appendChild(about);
  panel.appendChild(body);
  document.body.appendChild(panel);

  toggle.addEventListener('click', function () {
    var hidden = !body.hidden;
    body.hidden = hidden;
    toggle.textContent = hidden ? 'Show' : 'Hide';
    panel.classList.toggle('is-collapsed', hidden);
  });

  find.addEventListener('input', function () {
    var q = find.value.toLowerCase();
    for (var i = 0; i < rowEls.length; i++) {
      rowEls[i].line.hidden = q && rowEls[i].row.name.toLowerCase().indexOf(q) === -1;
    }
  });

  function choicesText() {
    var lines = [BUILD];
    for (var i = 0; i < rowEls.length; i++) {
      var row = rowEls[i].row, val = current(row), label = val;
      for (var o = 0; o < row.opts.length; o++) { if (row.opts[o][0] === val) { label = row.opts[o][1]; } }
      lines.push(row.name + ': ' + label);
    }
    return lines.join('\n');
  }

  copy.addEventListener('click', function () {
    out.value = choicesText();
    out.hidden = false;
    out.focus();
    out.select();
    var ok = false;
    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    copy.textContent = ok ? 'Choices copied' : 'Select the text below and copy it';
    setTimeout(function () { copy.textContent = 'Copy choices'; }, 2500);
  });

  function refresh() {
    for (var i = 0; i < rowEls.length; i++) {
      var val = current(rowEls[i].row);
      for (var b = 0; b < rowEls[i].btns.length; b++) {
        var on = rowEls[i].btns[b].getAttribute('data-value') === val;
        rowEls[i].btns[b].setAttribute('aria-pressed', on ? 'true' : 'false');
      }
    }
  }
  refresh();
}());
