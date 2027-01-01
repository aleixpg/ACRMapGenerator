### Fixed

- **A build when some of the game's files could not be extracted** (#741): the build stops there, names the files and says what to look at (retoc's Oodle library, the free space,
  an antivirus). Before, it went on and stopped later with "Could not find file ... T_RallyWales.uasset". A damaged Oodle
  library of retoc is put aside and downloaded again.
  A folder of extracted files from before this is extracted once more (fork extension, `mods/common/extract.ps1`).
