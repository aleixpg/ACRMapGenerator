### Fixed

- `mods/additive/build.ps1` writes a stage's container beside the one in `dist` and puts it in its place when it is whole
  (fork extension, `mods/common/container.ps1`): a build stopped there, or a full drive, leaves the earlier container.
  `scripts/install-ir-stages.ps1` stops at a stage whose container has a file missing or empty.
- `scripts/install-ir-stages.ps1` stacks on a stage mod with `[ ]` in its file name: it stopped at "not extracted".
- `scripts/install-ir-stages.ps1` stacks on `DT_StickersTrackLogos` too (fork extension): the rally plates another mod adds to
  the cars were gone after our install. `acr-additive own-rows` takes our own locations' rows out of such a table.
