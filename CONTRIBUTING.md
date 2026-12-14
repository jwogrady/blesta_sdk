# Contributing to blesta_sdk

Thanks for wanting to help. blesta_sdk is licensed under
[GNU AGPL-3.0-only](LICENSE) and maintained by John W. O'Grady.

## Contributor licence agreement

Before your first pull request can be merged you must sign a contributor
licence agreement (CLA). It grants John W. O'Grady the right to relicense your
contribution, which is what lets Status26 offer a commercial licence
alongside the AGPL. A sign-off (DCO) is not enough.

**The CLA text is pending legal review and not yet published.** Until it is,
outside contributions can't be merged. You're still welcome to open issues
and discuss changes.

## How to contribute

1. **Open an issue first.** Nothing is built without an issue: one issue, one
   branch, one pull request.
2. **Branch from `main`** as `<type>/<issue>-<topic>`, for example
   `fix/142-retry-after-parsing`.
3. **Set up the dev shell** with [Nix](https://nixos.org): `nix develop`
   (Python, uv, just and git), then `just setup`.
4. **Commit** using [Conventional Commits](https://www.conventionalcommits.org):
   `<type>(<optional scope>): <imperative summary>`, a body saying why, and
   `Refs #<issue>` (not `Closes`/`Fixes`; the maintainer closes issues).
   Types: `feat`, `fix`, `perf`, `refactor`, `docs`, `chore`, `ci`, `build`,
   `test`, `style`. Mark breaking changes with `!` or a `BREAKING CHANGE:`
   footer.
5. **Check and test** before pushing:
   - `just check`: ruff, black and pyright
   - `just test`: pytest, with coverage at 97% or more
6. **Open a pull request** against `main`. Its title must be a Conventional
   Commit: the maintainer squash-merges it, so the title becomes the commit
   on `main` and the release-notes line. Say what you verified and how.

New Python files start with the SPDX header (a test checks for it):

```python
# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 John W. O'Grady
```

Don't bump the version or edit `CHANGELOG.md` or
`.release-please-manifest.json`; release-please writes them.
