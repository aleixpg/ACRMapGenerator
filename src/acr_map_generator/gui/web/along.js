"use strict";
// Distances along a stage, as every step shows them: metres and km from the start line (S = 0), the way the stage is
// driven; less than 0 on the run-up before it. The one place they are worked out and written (the graph under the map,
// the map's tooltips, the lists): what comes from the app counts from the line's first point.
//
// `line`: a line built (built_view's line: m, lat, lon, start_m), a preview's route (along.route) or anything with a
// start_m (Pacenotes' and Cameras' view). With a variant picked, a line's distances are from the variant's own start.
const along = {};
// m along the line -> m from the start line
along.m = function (line, m) {
  const s = line.m ? variants.span(line) : null;
  if (!s) return m - (line.start_m || 0);
  const start = s.marks[0][0];
  return s.back ? start - m : m - start;
};
// "1.23", "1.23 km"
along.num = (line, m) => (along.m(line, m) / 1000).toFixed(2).replace("-0.00", "0.00");
along.text = (line, m) => `${along.num(line, m)} km`;
// a stretch's two ends in that text, the one driven first first
along.ends = function (line, from, to, say = along.text) {
  const ends = [from, to].sort((a, b) => along.m(line, a) - along.m(line, b));
  return ends.map((m) => say(line, m));
};
// the route on the roads of a preview (Route's, Terrain's) as such a line; its start line: its start placemark
const routes = new WeakMap();
along.route = function (p) {
  if (!routes.has(p.route)) routes.set(p.route, { m: kmAlong(p.route).map((k) => k * 1000), lon: p.route.map((c) => c[0]), lat: p.route.map((c) => c[1]) });
  const line = routes.get(p.route);
  const start = p.marks.find((m) => m.timing === "start");
  line.start_m = start && start.km != null ? start.km * 1000 : 0;
  return line;
};
// the same from km along that route
along.routeNum = (p, k) => along.num(along.route(p), k * 1000);
along.routeText = (p, k) => along.text(along.route(p), k * 1000);
along.routeEnds = (p, from, to, say) => along.ends(along.route(p), from * 1000, to * 1000, say);
