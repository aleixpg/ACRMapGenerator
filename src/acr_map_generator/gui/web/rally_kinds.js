// Props' rally day: its kinds (core/rally.py), their names, colours and size on the map, the panel's groups and the
// pictures shown on the mouse over. rally.js has the tools; terrain.js's tables (ROADSIDE, ROADSIDE_PICTURE) take these
// kinds too, for the map's split buttons and their pickers (view.js PROP_SETS). Loaded before both.
"use strict";

// kind -> name, plural, colour on the map, its size seen from above in metres (across, along where it looks);
// other: the same thing pointing the other way
const RALLY = {
  start: { name: "Start sign", plural: "Start signs", color: "#e53935" },
  time_control: { name: "Time control sign", plural: "Time control signs", color: "#fdd835" },
  zone_end: { name: "End of control sign", plural: "End of control signs", color: "#ffb74d" },
  finish_warning: { name: "Finish warning", plural: "Finish warnings", color: "#fdd835" },
  finish: { name: "Flying finish sign", plural: "Flying finish signs", color: "#e53935" },
  stop_3: { name: "STOP ahead, three stripes", plural: "STOP ahead, three stripes", color: "#ef9a9a" },
  stop_2: { name: "STOP ahead, two stripes", plural: "STOP ahead, two stripes", color: "#ef9a9a" },
  stop_1: { name: "STOP ahead, one stripe", plural: "STOP ahead, one stripe", color: "#ef9a9a" },
  stop: { name: "STOP sign", plural: "STOP signs", color: "#e53935" },
  radio_warning: { name: "Radio point warning", plural: "Radio point warnings", color: "#fdd835" },
  radio_point: { name: "Radio point", plural: "Radio points", color: "#42a5f5" },
  medical_warning: { name: "Medical point warning", plural: "Medical point warnings", color: "#fdd835" },
  medical_point: { name: "Medical point", plural: "Medical points", color: "#42a5f5" },
  tape: { name: "Red and white tape", plural: "Tapes", color: "#e53935", casing: "#ffffff" },
  no_public: { name: "No-public sign", plural: "No-public signs", color: "#ba68c8", size: [0.5, 0.1] },
  plastic_barrier: { name: "Plastic barrier", plural: "Plastic barriers", color: "#eceff1", size: [1.52, 0.54] },
  hay_bale: { name: "Hay bale", plural: "Hay bales", color: "#d4a94a", size: [1.5, 1.75] },
  ambulance: { name: "Ambulance", plural: "Ambulances", color: "#ffffff", size: [2.5, 6] },
  intervention_car: { name: "Intervention car", plural: "Intervention cars", color: "#ef5350", size: [2.4, 5.1] },
  service_car: { name: "Security car", plural: "Security cars", color: "#90caf9", size: [2.2, 5.1] },
  bale_left: { name: "Chicane bale ◄", plural: "Chicane bales ◄", color: "#e53935", size: [1.6, 1.6], other: "bale_right" },
  bale_right: { name: "Chicane bale ►", plural: "Chicane bales ►", color: "#e53935", size: [1.6, 1.6], other: "bale_left" },
  chevron_left: { name: "Chevron board ◄", plural: "Chevron boards ◄", color: "#e53935", size: [0.9, 0.1], other: "chevron_right" },
  chevron_right: { name: "Chevron board ►", plural: "Chevron boards ►", color: "#e53935", size: [0.9, 0.1], other: "chevron_left" },
  cone: { name: "Cone", plural: "Cones", color: "#ff7043", size: [0.34, 0.34] },
  spectator: { name: "Spectator", plural: "Spectators", color: "#ffd54f", size: [0.5, 0.3] },
};
for (const d of Object.values(RALLY)) {
  d.size = d.size || [0.76, 0.1];
  d.casing = d.casing || "#212121";
}
const RALLY_ROUND = ["bale_left", "bale_right", "cone", "spectator"];
const RALLY_CARS = ["ambulance", "intervention_car", "service_car"];
// the panel's rows: the server's groups (core/rally.py GROUPS) -> name, what Place by rules does, the icon's kind
const RALLY_GROUPS = {
  signs: ["Start, finish and STOP", "Start, end of control, flying finish with its warning 100 m before, STOP with its three boards before it, on both sides. Beside the road where the ground is level with it, else on the asphalt's edge. The car knocks them over", "stop"],
  points: ["Radio and medical", "Radio points at the start, the finish and every 2 km at most, a medical point by each ambulance; each warned 100 m before. Beside the road where the ground is level with it, else on the asphalt's edge. The car knocks them over", "radio_point"],
  tape: ["Red and white tape", "Across every side road, 3 m from the stage; on the outside of tight bends; in front of the spectators. Its poles come with it", "tape"],
  no_public: ["No-public signs", "Beside the tape of side roads and bends, and after crests", "no_public"],
  barriers: ["Barriers", "Plastic barriers behind each side road's tape", "plastic_barrier"],
  vehicles: ["Ambulance and cars", "An ambulance and the intervention car after the start, on level ground; another ambulance on the way from 15 km on", "ambulance"],
  chicane: ["Chicanes and hay bales", "By hand: the map's Chicane tool. Three rows 10 m apart: from one side of the road, from the other, and from the first again. Hay bales go where you want them too", "bale_left"],
  public: ["Spectators", "In groups behind a tape, where it is safe: 25 m from the road at its level, 10 m when 1 m above it, 3 m when 2 m above; never outside a bend or after a crest", "spectator"],
};

// --- the pictures, as terrain.js ROADSIDE_PICTURE: [text, svg], 1 m = 20 px, the road on the left ---
const RP_GROUND = '<path class="g" d="M0 62h160v28H0z"/><path class="r" d="M0 58h72v4H0z"/>';
const rpBoard = (fill, mark, w = 24, h = 23) =>
  `${RP_GROUND}<rect x="${100 - w / 2}" y="${62 - h}" width="${w}" height="${h}" rx="1" fill="${fill}" stroke="#222"/><g transform="translate(100 ${62 - h / 2})">${mark}</g>`;
const RP = {
  flag: '<path d="M-5 8V-8l10 4-10 4" fill="none" stroke="#111" stroke-width="1.6"/>',
  chequer: '<path d="M-6-5h4v4h-4zM2-5h4v4H2zM-2-1h4v4h-4z" fill="#111"/><path d="M-6-5H6V3H-6z" fill="none" stroke="#111"/>',
  clock: '<circle r="7" fill="none" stroke="#111" stroke-width="1.4"/><path d="M0-5V0l3 2" fill="none" stroke="#111" stroke-width="1.4"/>',
  end: '<path d="M-7 5L3-7M-3 6L7-6" stroke="#111" stroke-width="1.6"/>',
  stop: '<text y="3" text-anchor="middle" font-size="7.5" font-weight="700" fill="#fff">STOP</text>',
  radio: '<path d="M2-6l-5 7h3l-2 6 6-8H1z" fill="#111"/>',
  cross: '<path d="M-2-7h4v5h5v4H2v5h-4V2h-5v-4h5z" fill="#111"/>',
  no: '<circle r="7" fill="#fff" stroke="#d32f2f" stroke-width="2"/><path d="M-5 5L5-5" stroke="#d32f2f" stroke-width="2"/>',
};
const rpStripes = (n) =>
  `${RP_GROUND}<rect x="97" y="36" width="7" height="26" fill="#fff" stroke="#222" stroke-width=".7"/>` +
  Array.from({ length: n }, (_, i) => `<path d="M97 ${45 + i * 6}l7-4v3l-7 4z" fill="#d32f2f"/>`).join("");
const rpChevrons = (x, y, w, h, left) =>
  `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="#fff" stroke="#222" stroke-width=".7"/>` +
  Array.from({ length: Math.floor(w / 9) }, (_, i) => {
    const a = x + 2 + i * 9;
    return `<path d="M${left ? a + 5 : a} ${y + 1}l${left ? -4 : 4} ${h / 2 - 1} ${left ? 4 : -4} ${h / 2 - 1}" fill="none" stroke="#d32f2f" stroke-width="2.6"/>`;
  }).join("");
const rpCar = (body, tall, mark = "") =>
  `${RP_GROUND}<path d="M80 58V${tall ? 15 : 27}h${tall ? 46 : 34}l14 ${tall ? 20 : 12} 12 5v14z" fill="${body}" stroke="#222"/>` +
  `<circle cx="94" cy="57" r="6" fill="#222"/><circle cx="140" cy="57" r="6" fill="#222"/>${mark}`;
const RP_FEET = '<path d="M93 56v6M108 56v6" stroke="#555" stroke-width="1.5"/>';
const RALLY_PICTURE = {
  start: ["Where the stage starts, on both sides of the road", rpBoard("#e53935", RP.flag)],
  time_control: ["The clock before the start: the time control is coming", rpBoard("#fdd835", RP.clock)],
  zone_end: ["The end of the control zone, 25 m after the start", rpBoard("#ffcc80", RP.end)],
  finish_warning: ["The flying finish is coming, 100 m before it", rpBoard("#fdd835", RP.chequer)],
  finish: ["The flying finish: the time is taken here", rpBoard("#e53935", RP.chequer)],
  stop_3: ["The STOP is coming: the first of its three boards", rpStripes(3)],
  stop_2: ["The STOP is coming: the second of its three boards", rpStripes(2)],
  stop_1: ["The STOP is coming: the last of its three boards", rpStripes(1)],
  stop: ["Where the car stops after the finish", rpBoard("#e53935", RP.stop)],
  radio_warning: ["A radio point is coming, 100 m before it", rpBoard("#fdd835", RP.radio, 18, 24)],
  radio_point: ["A radio point", rpBoard("#64b5f6", RP.radio, 18, 24)],
  medical_warning: ["A medical point is coming, 100 m before it", rpBoard("#fdd835", RP.cross, 18, 24)],
  medical_point: ["A medical point, by its ambulance", rpBoard("#64b5f6", RP.cross, 18, 24)],
  tape: [
    "Red and white tape, 1 m high, on a pole every 4 m at most: stakes in soft ground, plastic poles on their foot on a road. The car breaks it and knocks its poles over",
    RP_GROUND + '<path d="M84 41v21M116 41v21M148 41v21" stroke="#8d6e3f" stroke-width="1.6"/><path d="M84 43q16 2.5 32 0t32 0" fill="none" stroke="#fff" stroke-width="3"/><path d="M84 43q16 2.5 32 0t32 0" fill="none" stroke="#d32f2f" stroke-width="3" stroke-dasharray="4 4"/>',
  ],
  no_public: ["No spectators here", `${RP_GROUND}<path d="M100 40v22" stroke="#8d6e3f" stroke-width="2"/><g transform="translate(100 34)">${RP.no}</g>`],
  plastic_barrier: ["A white plastic barrier, 1.5 m wide: the car knocks it over", RP_GROUND + '<path d="M85 62l3-16h24l3 16z" fill="#f5f5f5" stroke="#555"/>'],
  hay_bale: [
    "A round bale of hay, 1.5 m. Solid",
    RP_GROUND + '<circle cx="100" cy="47" r="15" fill="#d4a94a" stroke="#7a5a1c"/><circle cx="100" cy="47" r="9" fill="none" stroke="#7a5a1c"/><circle cx="100" cy="47" r="4" fill="none" stroke="#7a5a1c"/>',
  ],
  ambulance: ["The ambulance, in the livery of the stage's country. Solid", rpCar("#fff", true, '<path d="M100 24h4v5h5v4h-5v5h-4v-5h-5v-4h5z" fill="#d32f2f"/>')],
  intervention_car: ["The intervention car: an SUV. Solid", rpCar("#ef5350", false)],
  service_car: ["The security car. Solid", rpCar("#90caf9", false)],
  bale_left: ["The chicane's round bale with red and white chevrons pointing left, 1.6 m wide. Solid", RP_GROUND + rpChevrons(84, 37, 32, 25, true)],
  bale_right: ["The chicane's round bale with red and white chevrons pointing right, 1.6 m wide. Solid", RP_GROUND + rpChevrons(84, 37, 32, 25, false)],
  chevron_left: ["A board with chevrons pointing left, 0.9 m wide", RP_GROUND + rpChevrons(91, 42, 19, 14, true) + RP_FEET],
  chevron_right: ["A board with chevrons pointing right, 0.9 m wide", RP_GROUND + rpChevrons(91, 42, 19, 14, false) + RP_FEET],
  cone: ["An orange and white cone, 0.7 m high: the car knocks it over", RP_GROUND + '<path d="M96 61l3-13h2l3 13z" fill="#ff7043"/><path d="M97.7 55h4.6l.7 3h-6z" fill="#fff"/><path d="M93 61h14v1.5H93z" fill="#333"/>'],
  spectator: [
    "A spectator: one of the game's, dressed for the stage (winter clothes on snow)",
    RP_GROUND + '<g fill="#5c6bc0"><circle cx="100" cy="30.5" r="3.4"/><rect x="95.5" y="35" width="9" height="13" rx="3"/><rect x="96" y="47" width="3.5" height="15" rx="1"/><rect x="100.5" y="47" width="3.5" height="15" rx="1"/></g>',
  ],
};
