### Changed

- **IGN's point cloud downloads faster on a fast connection** (#688): IGN takes one request a second, so parts of a file
  that are not far apart (up to 2 MB) are now asked for in one, by how fast the answers come. In a test on 5 km of road,
  from Korea: 66 requests instead of 108, and 104 s instead of 156. More is downloaded for it (129 MB instead of 103), but
  no more is kept on the disk.
