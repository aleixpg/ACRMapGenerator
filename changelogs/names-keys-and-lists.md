### Fixed

- **Line breaks in a description**: a project's description of several lines, or a name with a tab or another control
  character in it, no longer leaves a project or stage file that does not open.
- **France, point cloud**: an empty or broken answer of IGN's server for the list of point cloud files is no longer kept.
  The next Fetch that reads the point cloud asks again, and a list is asked for again after 30 days.
- **Renaming a project**: drawing a line afterwards, or before Save, no longer makes a second folder that blocks the
  other name.
- **Author's key**: a backup also replaces the same key when this PC's file is damaged, or locked with a password you do
  not know any more. The old file is kept beside it.
- **Command line**: `build`, `status`, `validate`, `stage-ir` and `preview` say in one line that there is no such stage,
  and what is wrong in a stage file that does not load.
