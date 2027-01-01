# Security policy

## Reporting a vulnerability

Please **don't open a public issue** for security problems, for example a crafted stage file that writes outside
the projects folder, unsafe handling of downloaded files, or requests that leak personal data.

Report it privately through GitHub instead: on the repository page, open **Security → Report a vulnerability**
([private advisory form](https://github.com/icq4ever/ACRMapGenerator/security/advisories/new)).
Include what you found, the version (`pyproject.toml`), and how to reproduce it.

## Scope

ACR Map Generator runs on your PC.

**Files.** It reads and writes in these places, and in the files you choose yourself to open or export:

- its projects folder: each project's files, each stage's `build/` cache and `stage_ir/` results
  ([docs/projects.md](docs/projects.md))
- its app data and cache folders
- the builder's work folder, chosen in Settings
- the game's `~mods` folder, when you install or remove stages. It writes and removes only its own files there
  (`zz_acrmg_*`)

Stages are made from open data only. What the app reads from your own copy of the game, such as the co-driver's voices, stays
on your PC.

**Network.** It makes requests to:

- the open-data and map services it uses, listed in [docs/data-sources.md](docs/data-sources.md), and OpenStreetMap's
  Overpass API and place search
- GitHub, to see whether there is a newer version (Settings can turn this off)
- ACRMG Hub, only when you use an account there. You log in on its page in your browser, so the app never sees your password

The requests name only the app (`User-Agent: acr-map-generator/0.1`; to the hub, its name and version). Without an account,
they hold no personal data.

## Supported versions

Only the latest version gets fixes. This is a hobby project, so there is no guaranteed response time, but reports
are taken seriously.
