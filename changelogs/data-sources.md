### Fixed

- **Roads along the coast**: a piece of the sea beside the road, where the country's terrain model has no heights, no longer
  stops the Fetch ("no LiDAR HD coverage in this area"; France, Wales, Spain, Catalonia, Poland, Estonia).
- **France**: all of the point cloud's tiles along the road are found. Away from the middle of the country (Corsica, the
  Alps) some at the ends of a stage were missed, and with them trees, buildings and the road's brightness there.
- **Western England** (Shropshire, Herefordshire, Cheshire, Somerset): its stages are no longer given the Welsh LiDAR, which
  has nothing there. They use the worldwide terrain model, as the rest of England does.
- **Canary Islands**: the PNOA LiDAR files put in the project's folder are used, for trees, buildings and the road.
