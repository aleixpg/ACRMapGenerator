// Props' rally items changed in the 3D view (#420): the one clicked there is picked, with its card over the view;
// dragged over the ground, turned and removed as on the map, by the same changes (rally.change, rally.changeGroup).
// rally_edit3d.js has the mouse and the pieces; here is which item of the list each one is, and what is done to it.
// New ones, and the points of a tape or of crowd barriers, are for the map.
// Loaded after rally_groups.js.
"use strict";

// the 3D view is over the map here, to look around (not driving): items are picked and changed in it
rally.in3d = () => state.stepNo === STEP.props && !!state.stage && !$("view3d").hidden && !!window.viewer3d && !window.viewer3d.state.drive.on;

const rally3d = {
  made: null, // the list the pieces shown were made from (rally.show3d); null: none are there
  now: [], // each of those: its index in the list as it is now, null when it is gone
  grabbed: null, // the one being dragged: {i, members, by: [lon, lat] from where it was, null: not moved yet}
};
const rallyPlace = (o) => o.at || o.line[0];
const rallyBearing = ({ line, heading = 0 }) => {
  if (!line) return heading;
  const [a, b] = [line[0], line.at(-1)];
  return (Math.atan2((b[0] - a[0]) * Math.cos((a[1] * Math.PI) / 180), b[1] - a[1]) * 180) / Math.PI;
};
// which item each of the pieces' is now: the same one, or, in a list as long, the changed one in its place
rally3d.follow = function () {
  const same = (o) => JSON.stringify(o, (_, v) => (typeof v === "number" ? +v.toFixed(7) : v)); // as an undo brings it back
  const left = new Map();
  rally.data.objects.forEach((o, i) => {
    const key = same(o);
    if (left.has(key)) left.get(key).push(i);
    else left.set(key, [i]);
  });
  const now = this.made.map((o) => (left.get(same(o)) || []).shift() ?? null);
  if (this.made.length === rally.data.objects.length) {
    const taken = new Set(now);
    now.forEach((i, k) => i === null && !taken.has(k) && (now[k] = k));
  }
  this.now = now;
};
// the members of the one dragged, where it is now
rally3d.dragged = ({ members, by }, objects) => rally.movedGroup(members.map((i) => objects[i]), ...by);
// the pieces where the list's items are, the one being turned or dragged as it is now, and the one picked marked
rally3d.show = function () {
  if (!this.made) return;
  const objects = rally.data.objects.slice();
  const [n, g] = [rally.nudging, this.grabbed];
  if (n && n.i === rally.hl) n.members.forEach((i, k) => (objects[i] = n.turned[k]));
  if (g && g.by) this.dragged(g, objects).forEach((o, k) => (objects[g.members[k]] = o));
  const places = new Map();
  this.now.forEach((i, k) => {
    if (i === null) return places.set(k, null);
    const [a, b] = [this.made[k], objects[i]];
    const [from, to, turn] = [rallyPlace(a), rallyPlace(b), rallyBearing(b) - rallyBearing(a)];
    if (turn || from[0] !== to[0] || from[1] !== to[1]) places.set(k, { from, to, turn });
  });
  const members = rally.hl === null ? [] : rally.members(rally.hl);
  const o = objects[rally.hl];
  const frame = !o ? null : o.group ? rally.groupFrame(members.map((i) => objects[i])) : o.line ? null : { at: o.at, heading: o.heading || 0 };
  window.viewer3d.arrangeRally(places, this.now.flatMap((i, k) => (members.includes(i) ? [k] : [])), frame);
};
// the list as it is, until the server has placed it (rally.show3d)
rally.draw3d = function () {
  if (!rally3d.made || !rally.data || rally.label !== state.stage.label) return;
  rally3d.follow();
  const g = rally3d.grabbed;
  if (g && !g.members.includes(rally.hl)) rally3d.grabbed = null; // removed or undone while it was dragged
  rally3d.show();
};
// the 3D view came over the map or went (build.js set3d): the card goes along, and the one picked stays so
rally.place3d = function () {
  const on = rally.in3d();
  const box = rally.box;
  if (on && !rally3d.home) {
    if (planting.hl !== null) rally.closeCard(); // trees are changed on the map
    rally3d.home = { parent: box.parentNode, next: box.nextSibling };
    $("view3d").append(box);
  } else if (!on && rally3d.home) {
    rally3d.home.parent.insertBefore(box, rally3d.home.next);
    rally3d.home = null;
  } else return;
  rally.draw();
  if (rally.hl !== null && (on || rally.here())) rally.card(rally.hl); // it has a little less in 3D
};

// what the 3D view's mouse does (rally_edit3d.js); an item is there its number in the list the pieces were made from
rally.view3d = {
  on: () => rally.in3d() && rally.on() && rally.data.objects.length > 0,
  drawn(objects) {
    rally3d.made = objects;
    if (rally.in3d()) rally.draw3d();
  },
  name(k) {
    const o = rally.data.objects[rally3d.now[k]];
    return o ? RALLY[o.group ? GROUP_KIND : o.kind].name : "";
  },
  pick(k) {
    const i = k === null ? null : rally3d.now[k];
    if (i === null) return rally.closeCard();
    rally.pick(i);
    const o = rally.data.objects[i];
    setStatus(t(o.line && !o.group ? "props.status.linePicked3d" : "props.status.picked3d", { name: this.name(k) }));
  },
  // where the one about to be dragged stands
  grab(k) {
    rally.settle(); // a turn shown only
    const i = rally3d.now[k];
    rally3d.grabbed = { i, members: rally.members(i), by: null };
    return rallyPlace(rally.data.objects[i]);
  },
  drag([lon, lat]) {
    const g = rally3d.grabbed;
    if (terrain.at(L.latLng(lat, lon)).away > RALLY_REACH) return setStatus(t("props.status.tooFar")); // it stays there
    const [x, y] = rallyPlace(rally.data.objects[g.i]);
    g.by = [lon - x, lat - y];
    rally3d.show();
  },
  drop(keep) {
    rally.settle(); // turned while it was dragged
    const g = rally3d.grabbed;
    const { i, members, by } = g;
    rally3d.grabbed = null;
    if (!keep || !by) return rally.draw3d();
    const objects = rally3d.dragged(g, rally.data.objects);
    if (rally.data.objects[i].group) return rally.changeGroup(members, objects, "props.did.moved");
    rally.change((a) => (a[i] = objects[0]), t("props.did.moved", { name: RALLY[objects[0].kind].name }));
  },
};
