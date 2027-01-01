# One file per change

A pull request with a user-visible change adds a file here, and leaves [CHANGELOG.md](../CHANGELOG.md) alone: so two
pull requests are never in conflict over it. At the release the files are put together in the new version's section, then
deleted.

- **Name:** the ticket's number and a few words, as `614-game-on-another-pc.md`. Without a ticket, a few words are enough:
  `faster-point-cloud.md`. Small letters, digits and hyphens only.
- **Content:** the entry as it reads in the changelog, under `### Added`, `### Changed`, `### Deprecated`, `### Removed`,
  `### Fixed` or `### Security`. One file can have several of them.
- **Links** to files of the repository are written as from `CHANGELOG.md`: `docs/data-sources.md`, not
  `../docs/data-sources.md`.

```markdown
### Added

- **What it is, in a few words** (#614): what the user can do now, and where.
```

A change in `builder/` has its file in [builder/changelogs/](../builder/changelogs/), in the commit that changes
`builder/`.

`uv run python scripts/changelog.py check` checks the files; CI runs it too. At a release,
`uv run python scripts/changelog.py release 0.15.0` puts them together.
