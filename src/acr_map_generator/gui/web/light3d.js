// The 3D view's light: the sun and the moon where they are on a day and at an hour, the sky with its clouds and haze by the weather, the colours as a
// film has them (as the game's engine does), and the shadows they cast around the camera.
import * as THREE from "three";

const LOWEST = 0.07; // how high, at least, the sun or the moon lights from: its shadows would go on for ever
// clouds: how much of the sky they hide (0 to 1); sun, sky: how much light is left of each; haze: what of the view is lost
// in it, a metre; grey: how much of the sky's colour is gone
export const WEATHERS = {
  clear: { clouds: 0.3, sun: 1, sky: 1, haze: 0.00014, grey: 0 },
  clouds: { clouds: 0.58, sun: 0.85, sky: 1.1, haze: 0.0002, grey: 0.2 },
  overcast: { clouds: 1, sun: 0.12, sky: 1.9, haze: 0.0003, grey: 0.85 },
  fog: { clouds: 1, sun: 0.06, sky: 1.95, haze: 0.0035, grey: 1 },
};
const SEEN = 0.5; // the haze's density times how high the camera is, at most, for what is under it to show
const CASTS = 0.3; // less sun than that casts no shadow

// how far (hours) the clocks there are from universal time: this computer's zone when the place can be in it, summer time
// included, else the one of its longitude
export function clockAt(lon, day, hour) {
  const year = new Date().getFullYear(),
    ahead = (...at) => -new Date(year, ...at).getTimezoneOffset() / 60;
  const standard = Math.min(ahead(0, 1), ahead(6, 1)); // without summer time, so that a place is in the zone all year or never
  return Math.abs(standard - lon / 15) <= 2 ? ahead(0, day, hour) : Math.round(lon / 15);
}

// where the sun is, a unit vector (x east, y up, z south), on a day of the year (1 to 365) at an hour of the clocks at a place
// ({lat, lon} in degrees), as seen from there: under the horizon at night
export function sunAt(day, hour, { lat, lon }, clock = clockAt(lon, day, hour)) {
  const turn = (2 * Math.PI * (day - 1 + (hour - clock - 12) / 24)) / 365;
  // Spencer's series: the sun's height over the equator, and the minutes a sundial is ahead of the clock
  const over = 0.006918 - 0.399912 * Math.cos(turn) + 0.070257 * Math.sin(turn) - 0.006758 * Math.cos(2 * turn) + 0.000907 * Math.sin(2 * turn);
  const ahead = 229.18 * (0.000075 + 0.001868 * Math.cos(turn) - 0.032077 * Math.sin(turn) - 0.014615 * Math.cos(2 * turn) - 0.040849 * Math.sin(2 * turn));
  const west = THREE.MathUtils.degToRad(15 * (hour - clock - 12) + lon + ahead / 4),
    north = THREE.MathUtils.degToRad(lat);
  return new THREE.Vector3(
    -Math.cos(over) * Math.sin(west),
    Math.sin(north) * Math.sin(over) + Math.cos(north) * Math.cos(over) * Math.cos(west),
    Math.sin(north) * Math.cos(over) * Math.cos(west) - Math.cos(north) * Math.sin(over),
  );
}

// where the moon is, as sunAt, to about a degree; of this year (or `year`): it is elsewhere, and of another phase, in others
export function moonAt(day, hour, { lat, lon }, clock = clockAt(lon, day, hour), year = new Date().getFullYear()) {
  const { sin, cos, atan2, asin } = Math,
    rad = THREE.MathUtils.degToRad;
  const d = (Date.UTC(year, 0, day) + (hour - clock) * 3600e3 - Date.UTC(2000, 0, 1, 12)) / 86400e3; // days since J2000
  const far = rad(134.963 + 13.064993 * d),
    along = rad(218.316 + 13.176396 * d) + rad(6.289) * sin(far),
    off = rad(5.128) * sin(rad(93.272 + 13.22935 * d)),
    tilt = rad(23.4397);
  const right = atan2(sin(along) * cos(tilt) - Math.tan(off) * sin(tilt), cos(along)),
    over = asin(sin(off) * cos(tilt) + cos(off) * sin(tilt) * sin(along));
  const west = rad(280.16 + 360.9856235 * d + lon) - right,
    north = rad(lat);
  return new THREE.Vector3(-cos(over) * sin(west), sin(north) * sin(over) + cos(north) * cos(over) * cos(west), sin(north) * cos(over) * cos(west) - cos(north) * sin(over));
}

// every lit surface through a curve like the game's engine's: soft in the bright, deep in the dark
const FILM = `
vec3 asFilm(vec3 c) {
  c *= 0.72;
  return clamp(c * (2.51 * c + 0.03) / (c * (2.43 * c + 0.59) + 0.14), 0.0, 1.0);
}
`;
THREE.ShaderLib.lambert.fragmentShader = THREE.ShaderLib.lambert.fragmentShader
  .replace("void main() {", `${FILM}void main() {`)
  .replace("#include <tonemapping_fragment>", "gl_FragColor.rgb = asFilm(gl_FragColor.rgb);");

const SKY = `
#define MOON 0.0095 // its radius seen from here (rad), twice what it is
varying vec3 vToward;
uniform vec3 toSun, toMoon, horizon, zenith, glow;
uniform float hidden, disc, dark;  // clouds; how much of the sun is seen, and of the night
float hash(vec2 p) { p = fract(p * vec2(0.1031, 0.1130)); p += dot(p, p.yx + 33.33); return fract((p.x + p.y) * p.y); }
float noise(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), f.x), f.y);
}
float clouds(vec2 p) {
  float sum = 0.0, part = 0.5;
  for (int i = 0; i < 5; i++) { sum += part * noise(p); p = mat2(1.6, 1.2, -1.2, 1.6) * p + 7.3; part *= 0.5; }
  float from = mix(0.72, 0.1, hidden);
  return smoothstep(from, from + 0.3, sum);
}
void main() {
  vec3 to = normalize(vToward);
  float up = max(to.y, 0.0), near = max(dot(to, toSun), 0.0);
  vec3 c = mix(horizon, zenith, 1.0 - exp(-3.2 * up));
  c += disc * glow * (0.2 * pow(near, 6.0) + 0.3 * pow(near, 120.0) + smoothstep(0.99982, 0.9999, near));
  if (dark > 0.0) {
    vec3 cell = floor(to * 160.0);
    float star = hash(cell.xy + 17.0 * cell.z);
    c += dark * step(0.9975, star) * smoothstep(0.5, 0.0, length(fract(to * 160.0) - 0.5)) * vec3(0.8, 0.85, 1.0);
  }
  float apart = acos(clamp(dot(to, toMoon), -1.0, 1.0)) / MOON;
  if (apart < 1.0 && toMoon.y > -0.02) { // a ball lit by the sun: its phase
    vec3 side = normalize(to - toMoon * dot(to, toMoon) + 1e-6);
    vec3 face = side * apart - toMoon * sqrt(1.0 - apart * apart);
    float lit = smoothstep(-0.05, 0.2, dot(face, toSun)) * (0.85 + 0.3 * noise(9.0 * (face.xy + face.z)));
    c = mix(c, vec3(0.96, 0.95, 0.9), lit * mix(0.35, 1.0, dark) * smoothstep(1.0, 0.94, apart));
  }
  if (up > 0.02) {
    vec2 p = 1.3 * to.xz / (up + 0.12);
    float some = clouds(p), lit = clamp(0.75 + 0.6 * (some - clouds(p + 0.18 * toSun.xz)), 0.0, 1.0);
    vec3 shade = mix(horizon, vec3(0.62, 0.67, 0.74) * (0.1 + 0.9 * horizon.b), 0.7);
    vec3 cloud = mix(shade, mix(shade, 0.25 + 0.75 * glow, 0.35 + 0.65 * disc), lit);
    c = mix(c, cloud, 0.88 * some * smoothstep(0.02, 0.22, up));
  }
  gl_FragColor = vec4(c, 1.0);
}`;

function skyDome() {
  const colour = () => ({ value: new THREE.Vector3() });
  const material = new THREE.ShaderMaterial({
    uniforms: { toSun: colour(), toMoon: colour(), dark: { value: 0 }, horizon: colour(), zenith: colour(), glow: colour(), hidden: { value: 0 }, disc: { value: 1 } },
    vertexShader: "varying vec3 vToward;\nvoid main() {\n  vToward = position;\n  gl_Position = projectionMatrix * vec4(mat3(viewMatrix) * position, 1.0);\n}",
    fragmentShader: SKY,
    side: THREE.BackSide,
    depthTest: false,
    depthWrite: false,
  });
  const sky = new THREE.Mesh(new THREE.SphereGeometry(100, 32, 16), material);
  sky.renderOrder = -1000;
  sky.frustumCulled = false;
  sky.raycast = () => {};
  return sky;
}

const SHADOW_PX = 2048;
const SHADOW_M = 130; // m around the camera, on each side; more from high up
const REACH = 2500; // m the shadows' camera stands back
const REST = 120; // ms between two times they are cast while the camera goes

const mixed = (a, b, f) => a.map((v, i) => v + (b[i] - v) * f);

// {sky: its mesh, set(sun, moon, weather), through(metres), cast(camera, ground, what, on)}, added to a scene
export function light(scene, renderer) {
  const sky = skyDome(),
    around = new THREE.HemisphereLight(),
    sun = new THREE.DirectionalLight();
  scene.background = new THREE.Color();
  scene.fog = new THREE.FogExp2(0, 0);
  scene.add(around, sun, sun.target, sky);
  sun.shadow.mapSize.set(SHADOW_PX, SHADOW_PX);
  sun.shadow.bias = -0.1 / (2 * REACH);
  sun.shadow.normalBias = 0.06;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.autoUpdate = false;
  const toSun = new THREE.Vector3(), // or to the moon, at night
    across = new THREE.Vector3(), // the shadow map's axes in the world
    along = new THREE.Vector3();
  let was = null,
    casts = true,
    haze = 0;
  return {
    sky,
    // at: sunAt's; moon: moonAt's
    set(at, moon, weather) {
      const w = WEATHERS[weather] || WEATHERS.clear;
      const day = THREE.MathUtils.smoothstep(at.y, 0, 0.32), // 0: the sun is on the horizon
        night = 1 - THREE.MathUtils.smoothstep(at.y, -0.2, 0.0); // 1: the last of its light is gone
      // lights as from just over the horizon when it is lower
      const byMoon = at.y < -0.03,
        from = byMoon ? moon : at; // what lights
      const flat = Math.hypot(from.x, from.z) || 1,
        low = Math.max(LOWEST, from.y),
        wide = Math.sqrt(1 - low * low) / flat;
      toSun.set(from.x * wide, low, from.z * wide);
      const full = 0.5 - 0.5 * at.dot(moon); // how much of the moon is lit
      const moonlight = 0.95 * full * night * THREE.MathUtils.smoothstep(moon.y, 0, 0.1);
      const dim = (c, to) => mixed(c, to, night);
      const warm = mixed([1, 0.52, 0.24], [1, 0.93, 0.82], day);
      const greyed = (c) => mixed(c, Array(3).fill(0.3 * c[0] + 0.5 * c[1] + 0.2 * c[2]), 0.8 * w.grey);
      const horizon = dim(greyed(mixed([0.86, 0.66, 0.52], [0.76, 0.83, 0.89], day)), [0.09, 0.11, 0.16]),
        zenith = dim(greyed(mixed([0.24, 0.32, 0.5], [0.21, 0.42, 0.72], day)), [0.02, 0.03, 0.07]);
      const u = sky.material.uniforms;
      u.toSun.value.copy(at);
      u.toMoon.value.copy(moon);
      u.dark.value = night * (1 - w.grey);
      u.horizon.value.set(...horizon);
      u.zenith.value.set(...mixed(zenith, horizon, 0.7 * w.grey));
      u.glow.value.set(...dim(warm, [0.3, 0.34, 0.42]));
      u.hidden.value = w.clouds;
      u.disc.value = THREE.MathUtils.clamp((w.sun - 0.1) / 0.6, 0, 1) * (1 - night);
      scene.background.setRGB(...horizon, THREE.SRGBColorSpace);
      scene.fog.color.copy(scene.background);
      scene.fog.density = haze = w.haze;
      sun.color.setRGB(...(byMoon ? [0.62, 0.74, 1] : warm));
      sun.intensity = w.sun * (byMoon ? moonlight : 3.9 * (0.45 + 0.55 * day) * THREE.MathUtils.smoothstep(at.y, -0.03, 0.04));
      around.color.setRGB(...greyed(mixed([0.62, 0.56, 0.68], [0.5, 0.65, 0.92], day)));
      around.groundColor.setRGB(...mixed([0.13, 0.1, 0.09], [0.17, 0.14, 0.09], day));
      around.intensity = 2.1 * w.sky * (0.65 + 0.35 * day) * (1 - 0.5 * night);
      casts = w.sun >= CASTS && (byMoon ? moonlight > 0.05 : at.y > 0);
      across.set(0, 1, 0).cross(toSun).normalize();
      along.copy(toSun).cross(across);
      sun.position.copy(toSun);
      sun.target.position.set(0, 0, 0);
      was = null;
    },
    // the shadows around the camera, `ground` the height under it, when it went or `what` is drawn changed (a string); not
    // `on`: none. False while they are late: to be called again
    // the haze thinned for the stage to be seen from that high; 0: as the weather has it
    through(metres) {
      scene.fog.density = metres > 0 ? Math.min(haze, SEEN / metres) : haze;
    },
    cast(camera, ground, what, on) {
      sun.castShadow = on && casts;
      if (!sun.castShadow) {
        was = null;
        return true;
      }
      const high = Math.max(1, camera.position.y - ground);
      const half = SHADOW_M * 1.5 ** Math.max(0, Math.ceil(Math.log(high / 70) / Math.log(1.5)));
      const step = half / 12;
      const at = [camera.position.x, ground, camera.position.z].map((v) => Math.round(v / step));
      const now = `${half} ${at} ${what}`;
      if (was?.now === now) return true;
      const t = performance.now();
      if (was && t - was.t < REST) return false;
      was = { now, t };
      // moved by whole pixels of the map: its edges do not swim
      const c = new THREE.Vector3(...at).multiplyScalar(step),
        px = (2 * half) / SHADOW_PX;
      for (const axis of [across, along]) {
        const d = c.dot(axis);
        c.addScaledVector(axis, Math.round(d / px) * px - d);
      }
      sun.target.position.copy(c);
      sun.position.copy(c).addScaledVector(toSun, REACH);
      Object.assign(sun.shadow.camera, { left: -half, right: half, top: half, bottom: -half, near: 1, far: 2 * REACH });
      sun.shadow.camera.updateProjectionMatrix();
      renderer.shadowMap.needsUpdate = true;
      return true;
    },
  };
}
