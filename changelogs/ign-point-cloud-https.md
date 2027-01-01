### Fixed

- **France's LiDAR point cloud** is downloaded again when IGN's server does not answer plain `http://` addresses ("point
  cloud request failed (ConnectTimeout ...)"): the app now asks for the files over `https://`. What was downloaded before is kept.
