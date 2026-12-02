# Contributing

Issues and pull requests are welcome. Keep changes small and in the spirit of the project:

- **No dependencies.** The helper uses the Python standard library only and starts no subprocesses.
- **Safari 12 first.** `web/` is plain ES5 with no build step. Check every JS file with
  `npx --yes acorn@8 --ecma5 --silent <file>`, one file at a time, and avoid CSS that Safari 12 lacks
  (flex `gap`, `clamp()`, `:is()`, `inset`, `aspect-ratio`, `:focus-visible`, `dvh`).
- **No inline scripts or styles.** The page runs under a strict Content Security Policy.
- **Design changes follow `DESIGN.md`.** Add a decision log line for anything that changes how the panel looks or
  behaves.
- **Tests pass:** `python3 -m unittest discover -s tests`.
- Add a line under `[Unreleased]` in `CHANGELOG.md`.

Please report security problems privately; see `SECURITY.md`.
