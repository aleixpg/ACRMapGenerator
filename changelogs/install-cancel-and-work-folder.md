### Fixed

- **Cancel while a stage is taken out of the game**: once the game's files are being changed, the job goes on to its end.
  Before, the stage was out, but the next install put it back.
- **Cancel during the last step of an install**: when that step fails, **8 · Install** says so and why, no longer only that
  it was stopped.
- **A build stopped while the stage's files were written**, or a full drive: the half-written stage is no longer taken along
  by the next install of another stage, which then failed. When that stage is in the game, the install stops and names it.
- **Builder work folder** (Settings): a folder with `,` `;` `[` or `]` in its path is refused with the reason;
  every install in it failed. One with a typographic apostrophe, as `Jean’s mods`, works.
