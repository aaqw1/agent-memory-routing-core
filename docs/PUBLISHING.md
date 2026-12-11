# Before publishing

Steps for anyone who pushes this repository, or a fork of it, somewhere public.

- `python scripts/check_leaks.py` must pass. It checks every file git would commit (and its staged copy when
  that differs), the readable text inside binary files, file names, branch and tag names, and the names, emails
  and messages of every commit, for URNs, emails, tokens, signed links and key-shaped strings, plus private
  words read from `.leakwords` (gitignored, never committed), which it also searches in the raw bytes of every
  file. It lowers the risk; it cannot prove a repository is clean: a word that is misspelled, translated,
  very short and glued to other text, or not on the list passes, and so does anything already pushed.
- `git config core.hooksPath scripts/hooks` runs it before every commit in your clone (each clone has to do
  this once; on Linux and macOS the hook file must also be executable: `git add --chmod=+x
  scripts/hooks/pre-commit`). CI runs the tests, the golden set and the built-in leak patterns on every push; it
  does not have the private word list, so the private words are only checked where that file exists.
- The data in `packs/snowdon/` is derived from Autodesk's public Snowdon Towers sample models (names and
  geometry) plus invented asset properties. The MIT license covers the code; the sample models remain
  Autodesk's.
- The browser demo is published to GitHub Pages by `.github/workflows/pages.yml` on every push to `master`. It
  publishes only `demo/`, `agent_core/` and `packs/snowdon/`. Pages must be turned on once, with "GitHub
  Actions" as the source (repository Settings, Pages).
