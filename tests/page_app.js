// A stand-in for the app behind the page (window.pywebview.api) in tests: two projects, A and B, each with an SS1, held
// here as the app's session would hold them. Used by browser_page.py.
(() => {
  const line = (lon, lat) => Array.from({ length: 12 }, (_, i) => [lon + i * 0.002, lat + (i % 3) * 0.0006]);
  const stage = (label, id, lon, lat) => ({
    label, stage_id: id, name: label, code: label, file: label, place: "", line: "", trace: line(lon, lat), length_km: 2,
    marks: [{ name: "Start", lon, lat, timing: "start" }], color: null, edited: false, in_folder: true, new: false,
    deleted: false, unknown: [], side_roads: null, exists: true,
  });
  const copy = (x) => JSON.parse(JSON.stringify(x));
  const projects = {
    A: { id: "aaa", stages: [stage("SS1", "aaa_ss1", 9, 42), stage("SS2", "aaa_ss2", 9.1, 42)] },
    B: { id: "bbb", stages: [stage("SS1", "bbb_ss1", 2, 48)] },
  };
  // open: the project open; calls: [name, ...arguments]; delay: name -> ms; answers: name -> a function in place of the one here
  const app = (window.app = { projects, open: "A", calls: [], delay: {}, answers: {}, side: {}, notes: {} });
  const of = (label) => projects[app.open].stages.find((s) => s.label === label);
  const side = (label) => (app.side[app.open + label] ||= { roads: [], zones: [] });
  const notes = (label) => (app.notes[app.open + label] ||= []);
  const edited = (label, change) => (Object.assign(of(label), change, { edited: true }), { edited: true });
  const rows = (row) => Object.fromEntries(projects[app.open].stages.map((s) => [s.label, row]));
  const file = () => ({
    name: app.open, file: app.open, project: `C:/p/${app.open}`, saved: true, warnings: [], stages: [], pacenotes_unsaved: [],
    terrain_unsaved: [], menu_unsaved: false, location: { id: projects[app.open].id, name: app.open, country: "France" },
    location_edited: false, description: "", author: "", licence: "", licences: [],
  });
  const noteView = (label) => ({ edits: notes(label).map((id) => ({ id })), versions: null, crests: true, line: [], variants: [] });
  const surfaces = ["Tarmac", "Gravel"].map((name) => ({ name, category: name, color: "#888", looks: [] }));
  const here = {
    info: () => ({ surfaces, road_looks: {}, road_auto: {}, advanced_ranges: {}, gravels: ["Gravel"], initial_file: null, app: { version: "0" }, theme: "light", view3d: {}, language: "en" }),
    log: () => ({ lines: [], downloads: [] }),
    outlines: () => ({ stages: copy(projects[app.open].stages) }),
    outline: (label) => copy(of(label)),
    looks: () => ({ stages: rows({ file: null }), road_looks: {}, road_auto: {} }),
    build_states: () => ({ stages: rows({ state: "current", todo: [] }), job: null }),
    fetch_states: () => ({ stages: rows({ state: "current", missing: [], todo: [] }), job: null }),
    variants: () => ({ variants: [] }),
    set_line: (label, trace) => edited(label, { trace }),
    set_marks: (label, marks) => edited(label, { marks }),
    set_side_roads: (label, roads) => ((side(label).roads = roads), edited(label, {})), // the zones are kept
    set_side_zones: (label, zones) => ((side(label).zones = zones), edited(label, {})),
    restore_side_roads: (label, roads, zones) => ((app.side[app.open + label] = { roads, zones }), edited(label, {})),
    pacenote_view: noteView,
    set_pacenote_edits: (label, edits) => ((app.notes[app.open + label] = edits.map((e) => e.id)), noteView(label)),
    save: () => (projects[app.open].stages.forEach((s) => (s.edited = false)), { file: file(), path: "p" }),
    preview: (label) => {
      const s = copy(of(label));
      const start = { start: "Gravel", changes: [], looks: [], stretches: [] };
      return {
        label, stage_id: s.stage_id, file: s.file, location: file().location, crs: "EPSG:2154", route_km: 2, roads: [], road_runs: [],
        trace: s.trace, route: s.trace, marks: s.marks.map((m) => ({ ...m, surface: null, km: 0, off_m: 0 })),
        segments: [{ style: "Gravel", coords: s.trace }], surfaces: { source: "placemarks", ...start }, osm_surfaces: { source: "OSM", ...start },
        side_roads: copy({ source: "edited", ...side(label) }), warnings: [], errors: [], edited: s.edited,
      };
    },
  };
  const none = ["check_update", "old_projects", "backgrounds", "old_named_stages", "old_named", "welcome"];
  const call = (name) => async (...args) => {
    if (name !== "log") app.calls.push([name, ...copy(args)]);
    if (app.delay[name]) await wait(app.delay[name]);
    const answer = app.answers[name] || here[name];
    return answer ? answer(...args) : none.includes(name) ? null : {};
  };
  window.pywebview = { api: new Proxy({}, { get: (_, name) => call(name) }) };
  window.confirm = () => true;
  window.alert = () => {};
  window.wait = (ms) => new Promise((done) => setTimeout(done, ms));
  window.openProject = async (name) => {
    for (const d of document.querySelectorAll("dialog[open]")) d.close();
    app.open = name;
    await openFile(file());
    await wait(200);
    app.calls = [];
  };
  window.pickStage = async (label) => {
    await selectStage(state.outlines.find((o) => o.label === label));
    await wait(200);
  };
  // headless, with its clock run ahead, the browser does not always send the dialog's close event
  window.closeDialog = (id, value) => {
    const d = document.getElementById(id);
    d.close(value);
    d.dispatchEvent(new Event("close"));
  };
  window.pressKey = async (key, more = {}) => {
    document.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...more }));
    await wait(300);
  };
})();
