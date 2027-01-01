// The 3D view's ground in the game's own textures (install/game_textures.py), in place of the Ground look's plain colours:
// one texture array for every stage shown, and a material per stage that picks each point's class as the plain colours do
// (builds/ground_look.py), then lays the class's textures by the builder's repeat, saturation and tint.
import * as THREE from "three";

const DXGI = { 71: "BC1", 72: "BC1", 77: "BC3", 78: "BC3", 83: "BC5", 98: "BC7", 99: "BC7" };
const BLOCK = { BC1: 8, BC3: 16, BC5: 16, BC7: 16 };
const GL_FORMAT = { BC1: THREE.RGB_S3TC_DXT1_Format, BC3: THREE.RGBA_S3TC_DXT5_Format, BC5: THREE.RED_GREEN_RGTC2_Format, BC7: THREE.RGBA_BPTC_Format };

// a .dds of the builder's tex-export: its compression, and its mips down from the largest
export function parseDds(buffer) {
  const d = new DataView(buffer);
  if (buffer.byteLength < 148 || d.getUint32(0, true) !== 0x20534444 || d.getUint32(84, true) !== 0x30315844) throw new Error("not a texture");
  const format = DXGI[d.getUint32(128, true)];
  if (!format) throw new Error(`DXGI format ${d.getUint32(128, true)}`);
  const mips = [];
  let height = d.getUint32(12, true),
    width = d.getUint32(16, true),
    at = 148;
  for (let n = d.getUint32(28, true); n > 0; n--) {
    const size = Math.ceil(width / 4) * Math.ceil(height / 4) * BLOCK[format];
    if (at + size > buffer.byteLength) break;
    mips.push({ data: new Uint8Array(buffer, at, size), width, height });
    at += size;
    width = Math.max(1, width >> 1);
    height = Math.max(1, height >> 1);
  }
  if (!mips.length) throw new Error("no picture in it");
  return { format, mips };
}

// a BC1 mip as RGBA bytes, for a graphics card that does not read it
export function decodeBc1({ data, width, height }) {
  const out = new Uint8Array(4 * width * height);
  const pal = new Uint8Array(12);
  const across = Math.ceil(width / 4);
  for (let b = 0; 8 * b < data.length; b++) {
    const o = 8 * b,
      c0 = data[o] | (data[o + 1] << 8),
      c1 = data[o + 2] | (data[o + 3] << 8);
    [c0, c1].forEach((c, i) => {
      pal[3 * i] = ((c >> 11) * 255) / 31;
      pal[3 * i + 1] = (((c >> 5) & 63) * 255) / 63;
      pal[3 * i + 2] = ((c & 31) * 255) / 31;
    });
    for (let k = 0; k < 3; k++) {
      pal[6 + k] = c0 > c1 ? (2 * pal[k] + pal[3 + k]) / 3 : (pal[k] + pal[3 + k]) / 2;
      pal[9 + k] = c0 > c1 ? (pal[k] + 2 * pal[3 + k]) / 3 : 0;
    }
    const bx = 4 * (b % across),
      by = 4 * Math.floor(b / across);
    for (let i = 0; i < 16; i++) {
      const x = bx + (i % 4),
        y = by + (i >> 2);
      if (x >= width || y >= height) continue;
      const p = 3 * ((data[o + 4 + (i >> 2)] >> (2 * (i % 4))) & 3);
      out.set([pal[p], pal[p + 1], pal[p + 2], 255], 4 * (y * width + x));
    }
  }
  return out;
}

// which mips of the parsed textures make one array: those of the commonest compression, from the size that the most of them
// have (at least a quarter of the commonest full size: one small texture does not make them all small), as many levels as all
// of them have; {format, names, levels: [[mip, ...] per level]}
export function commonMips(parsed) {
  const commonest = (values) => {
    const n = new Map();
    for (const v of values) n.set(v, (n.get(v) || 0) + 1);
    return [...n].sort((a, b) => b[1] - a[1])[0]?.[0];
  };
  const size = (m) => `${m.width}x${m.height}`;
  const format = commonest([...parsed.values()].map((t) => t.format));
  const all = [...parsed].filter(([, t]) => t.format === format).map(([name, t]) => ({ name, mips: t.mips, by: new Map(t.mips.map((m) => [size(m), m])) }));
  if (!all.length) return { format, names: [], levels: [] };
  const full = commonest(all.map((t) => size(t.mips[0])));
  const like = all.find((t) => size(t.mips[0]) === full);
  const base = like.mips.slice(0, 3).reduce((best, m) => {
    const n = all.filter((t) => t.by.has(size(m))).length;
    return n > best.n ? { n, m } : best;
  }, { n: 0 }).m;
  const some = all.filter((t) => t.by.has(size(base)));
  const levels = like.mips
    .filter((m) => m.width <= base.width && m.height <= base.height)
    .map((m) => some.map((t) => t.by.get(size(m))));
  const gap = levels.findIndex((l) => !l.every(Boolean));
  return { format, names: some.map((t) => t.name), levels: gap < 0 ? levels : levels.slice(0, gap) };
}

const READS = { BC1: "WEBGL_compressed_texture_s3tc_srgb", BC3: "WEBGL_compressed_texture_s3tc_srgb", BC5: "EXT_texture_compression_rgtc", BC7: "EXT_texture_compression_bptc" };
const DECODED = 1024; // px: the largest decoded, eight times the memory of the same one as it is

// each file (its /Game/ path: address) as `read` makes it; one that cannot be read is left out
export async function fetched(urls, read) {
  const got = new Map();
  await Promise.all(
    Object.entries(urls).map(async ([path, url]) => {
      try {
        const r = await fetch(url);
        if (!r.ok) throw new Error(`error ${r.status}`);
        got.set(path, read(await r.arrayBuffer()));
      } catch (e) {
        console.warn(path, e);
      }
    })
  );
  return got;
}

// a parsed texture for the graphics card, on its own
export function pictureOf({ format, mips }, renderer) {
  let texture;
  if (renderer.extensions.has(READS[format])) {
    texture = new THREE.CompressedTexture(mips, mips[0].width, mips[0].height, GL_FORMAT[format]);
    texture.minFilter = mips.length > 1 ? THREE.LinearMipmapLinearFilter : THREE.LinearFilter;
  } else if (format === "BC1") {
    const mip = mips.find((x) => x.width <= DECODED) || mips[mips.length - 1];
    texture = new THREE.DataTexture(decodeBc1(mip), mip.width, mip.height);
    texture.generateMipmaps = true;
    texture.minFilter = THREE.LinearMipmapLinearFilter;
  } else throw new Error(`this graphics card does not read ${format}`);
  texture.magFilter = THREE.LinearFilter;
  texture.colorSpace = format === "BC5" ? THREE.NoColorSpace : THREE.SRGBColorSpace; // two numbers: which way a surface faces
  texture.needsUpdate = true;
  return texture;
}

// The textures (their /Game/ path: address) in one array on the graphics card: {texture, layers: Map(path: layer)}; null when
// none could be read. One that cannot, or of another compression than most, has no layer: its class keeps its plain colour.
// colours: what they are, and not numbers
export async function loadGroundTextures(urls, renderer, colours = true) {
  const parsed = await fetched(urls, parseDds);
  let { format, names, levels } = commonMips(parsed);
  if (!levels.length) return null;
  let texture;
  if (renderer.extensions.has(READS[format])) {
    const mipmaps = levels.map((mips) => {
      const data = new Uint8Array(mips.reduce((n, m) => n + m.data.length, 0));
      let at = 0;
      for (const m of mips) data.set(m.data, at), (at += m.data.length);
      return { data, width: mips[0].width, height: mips[0].height };
    });
    texture = new THREE.CompressedArrayTexture(mipmaps, mipmaps[0].width, mipmaps[0].height, names.length, GL_FORMAT[format]);
    texture.minFilter = mipmaps.length > 1 ? THREE.LinearMipmapLinearFilter : THREE.LinearFilter;
  } else if (format === "BC1") {
    const mips = levels.find((l) => l[0].width <= DECODED) || levels[levels.length - 1],
      { width, height } = mips[0];
    const data = new Uint8Array(4 * width * height * mips.length);
    mips.forEach((m, i) => data.set(decodeBc1(m), i * 4 * width * height));
    texture = new THREE.DataArrayTexture(data, width, height, mips.length);
    texture.generateMipmaps = true;
    texture.minFilter = THREE.LinearMipmapLinearFilter;
  } else return null;
  texture.magFilter = THREE.LinearFilter;
  texture.colorSpace = colours ? THREE.SRGBColorSpace : THREE.NoColorSpace;
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  texture.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
  texture.needsUpdate = true;
  return { texture, layers: new Map(names.map((n, i) => [n, i])) };
}

// every texture a stage's Ground look draws (ng: ir_scene's native_ground; codes: its meshes' surface codes)
export function wantedTextures(ng, codes) {
  const { classes, linings, cover } = ng.textures;
  const sets = [...Object.values(classes), ...[...codes].map((c) => linings[c] || []), ...(ng.cover ? Object.values(cover) : [])];
  return [...new Set(sets.flat().map((x) => x.texture))];
}

// a stage's classes in the order the material numbers them: its own, the surface codes drawn in a texture of their own, then
// the land cover map's (by their colour there)
function classList(ng) {
  const { classes, linings, cover } = ng.textures;
  return [
    ...Object.entries(classes).map(([name, looks]) => ({ name, colour: ng.classes[name], looks })),
    ...Object.entries(linings).map(([name, looks]) => ({ name, colour: ng.codes[name], looks })),
    ...(ng.cover ? Object.entries(cover).map(([colour, looks]) => ({ name: colour, colour, looks })) : []),
  ];
}

// for a mesh's vertices (groundColours): its surface code's class number, FLAT for one drawn in its colour, SORTED on the
// terrain, where the material tells by the slope and the map
export const SORTED = -1,
  FLAT = -2,
  ROAD = -3; // and below: a road, in its style's number under it, or in its colour until the textures are there
export function classNumber(ng, code) {
  const { classes, linings } = ng.textures;
  if (code in linings) return Object.keys(classes).length + Object.keys(linings).indexOf(code);
  if (code in ng.codes && !(code in ng.code_classes)) return FLAT;
  return Object.keys(classes).indexOf(ng.code_classes[code] || "grass");
}

// the land cover map's picture (viewer3d.js loadCover) as each cell's class number + 1, 0 without one
function coverTexture(cover, list) {
  const number = new Map(list.flatMap((c, i) => (c.name[0] === "#" ? [[parseInt(c.name.slice(1), 16), i + 1]] : [])));
  const data = new Uint8Array(cover.w * cover.h);
  for (let i = 0; i < data.length; i++) {
    const k = 4 * i;
    if (cover.px[k + 3]) data[i] = number.get((cover.px[k] << 16) | (cover.px[k + 1] << 8) | cover.px[k + 2]) || 0;
  }
  const tex = new THREE.DataTexture(data, cover.w, cover.h, THREE.RedFormat);
  tex.needsUpdate = true;
  return tex;
}

const VERTEX = `
attribute float groundClass;
flat varying float vGroundClass;
varying highp vec3 vGroundAt;
varying vec3 vGroundUp;
varying highp vec3 vGroundSeen;
#ifdef ROADS
attribute vec4 groundRoad;
varying highp vec4 vGroundRoad;
#endif
`;

const FRAGMENT = `
precision highp sampler2DArray;
flat varying float vGroundClass;
varying highp vec3 vGroundAt;
varying vec3 vGroundUp;
varying highp vec3 vGroundSeen;
uniform sampler2DArray groundMaps;
uniform vec3 groundFlat[CLASSES];  // a class's plain colour, for a texture that is not there
uniform ivec2 groundLooks[CLASSES];  // its first look and how many
uniform vec3 groundLook[LOOKS];  // the layer (-1: none), metres per repeat, saturation
uniform vec3 groundTint[LOOKS];
uniform vec2 groundSlopes;  // dirt, rock: degrees
uniform float groundSoft;  // degrees over which a bank runs into the ground
uniform float groundPatch;
uniform float groundFar;  // m from the camera: a texture runs into its plain colour before it
uniform float groundSeed;
#ifdef GROUND_COVER
uniform sampler2D groundCover;
uniform highp vec4 groundCoverAt;
#endif

float groundHash(highp vec2 p) {
  highp uvec2 q = uvec2(ivec2(p)) * uvec2(1597334673u, 3812015801u) + uint(groundSeed) * 2798796415u;
  highp uint n = (q.x ^ q.y) * 1597334673u;
  n = (n ^ (n >> 15)) * 2246822519u;
  return float(n >> 8) / 16777216.0;
}
float groundNoise(highp vec2 p) {
  highp vec2 i = floor(p);
  vec2 f = p - i;
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(groundHash(i), groundHash(i + vec2(1, 0)), f.x), mix(groundHash(i + vec2(0, 1)), groundHash(i + vec2(1, 1)), f.x), f.y);
}

// where a point is on a texture laid from above, or on a steep face from its side: metres, and how fast they change
highp vec2 groundUv;
highp vec2 groundDx;
highp vec2 groundDy;
void groundPlace(vec3 n) {
  highp vec3 dx = dFdx(vGroundAt), dy = dFdy(vGroundAt);
  vec3 a = abs(n);
  if (a.y >= max(a.x, a.z)) { groundUv = vGroundAt.xz; groundDx = dx.xz; groundDy = dy.xz; }
  else if (a.x >= a.z) { groundUv = vec2(vGroundAt.z, -vGroundAt.y); groundDx = vec2(dx.z, -dx.y); groundDy = vec2(dy.z, -dy.y); }
  else { groundUv = vec2(vGroundAt.x, -vGroundAt.y); groundDx = vec2(dx.x, -dx.y); groundDy = vec2(dy.x, -dy.y); }
}
vec3 groundTexture(int look, int cls) {
  vec3 l = groundLook[look];
  float far = length(vGroundSeen);
  if (l.x < 0.0 || far >= groundFar) return groundFlat[cls];
  vec3 c = textureGrad(groundMaps, vec3(groundUv / l.y, l.x), groundDx / l.y, groundDy / l.y).rgb;
  c = mix(vec3(dot(c, vec3(0.2126, 0.7152, 0.0722))), c, l.z) * groundTint[look];
  return mix(c, groundFlat[cls], smoothstep(0.7, 1.0, far / groundFar));
}
// a class's textures, one or two of them in patches (the builder takes no more)
vec3 groundOf(int cls) {
  ivec2 looks = groundLooks[cls];
  if (looks.y < 2) return groundTexture(looks.x, cls);
  float other = smoothstep(0.45, 0.55, groundNoise(vGroundAt.xz / groundPatch));
  if (other <= 0.0) return groundTexture(looks.x, cls);
  if (other >= 1.0) return groundTexture(looks.x + 1, cls);
  return mix(groundTexture(looks.x, cls), groundTexture(looks.x + 1, cls), other);
}
vec3 groundColour() {
  vec3 n = normalize(vGroundUp);
  groundPlace(n);
  if (vGroundClass > -0.5) return groundOf(int(vGroundClass + 0.5));
  float deg = degrees(acos(min(1.0, abs(n.y))));
  if (deg >= groundSlopes.y) return groundOf(ROCK);
  float bank = groundSoft > 0.0 ? smoothstep(-0.5, 0.5, (deg - groundSlopes.x) / groundSoft) : step(groundSlopes.x, deg);
  if (bank >= 1.0) return groundOf(DIRT);
  int cls = GRASS;
#ifdef GROUND_COVER
  // the map's cells are squares: looked up a little off, their borders wander as in a field
  highp vec2 off = vec2(groundNoise(vGroundAt.xz * 0.7), groundNoise(vGroundAt.zx * 0.7 + 31.0)) - 0.5;
  highp vec2 at = (vGroundAt.xz + 3.0 * off - groundCoverAt.xy) / (groundCoverAt.zw - groundCoverAt.xy);
  if (all(greaterThanEqual(at, vec2(0.0))) && all(lessThan(at, vec2(1.0)))) {
    int there = int(textureLod(groundCover, at, 0.0).r * 255.0 + 0.5);
    if (there > 0) cls = there - 1;
  }
#endif
  vec3 c = groundOf(cls);
  return bank > 0.0 ? mix(c, groundOf(DIRT), bank) : c;
}
#ifdef ROADS
varying highp vec4 vGroundRoad;  // metres from its middle, along it, to its border; 1: another road
uniform sampler2DArray roadMaps;
uniform vec4 roadLook[3 * ROADS];  // the layer (-1: none), metres per repeat, saturation, power
uniform vec3 roadTint[3 * ROADS];
vec2 roadFacing = vec2(0.0);  // the way it faces, off the ground's
#ifdef ROAD_FACES
uniform sampler2DArray roadFaces;
uniform float roadFace[3 * ROADS];
#endif

vec2 roadFaces2(int look) {
#ifdef ROAD_FACES
  float t = roadLook[look].y;
  if (roadFace[look] >= 0.0) return 2.0 * textureGrad(roadFaces, vec3(groundUv / t, roadFace[look]), groundDx / t, groundDy / t).rg - 1.0;
#endif
  return vec2(0.0);
}
vec3 roadLayer(int look) {
  vec4 l = roadLook[look];
  vec3 c = textureGrad(roadMaps, vec3(groundUv / l.y, l.x), groundDx / l.y, groundDy / l.y).rgb;
  c = max(mix(vec3(dot(c, vec3(0.2126, 0.7152, 0.0722))), c, l.z), 0.0);
  return pow(c, vec3(l.w)) * roadTint[look];
}
vec3 roadColour(vec3 plain) {
  int look = 3 * int(-2.5 - vGroundClass);
  if (groundFar <= 0.0 || roadLook[look].x < 0.0) return plain;
  groundPlace(normalize(vGroundUp));
  float own = 1.0 - clamp(vGroundRoad.w, 0.0, 1.0), off = abs(vGroundRoad.x);
  float streaks = groundNoise(vec2(2.5 * vGroundRoad.x, 0.12 * vGroundRoad.y)), spots = groundNoise(1.7 * vGroundAt.xz);
  float track = own * exp(-pow((off - 0.75) / 0.32, 2.0));  // where the wheels run
  vec3 c = roadLayer(look);
  roadFacing = roadFaces2(look);
  if (roadLook[look + 1].x >= 0.0) {
    float packed = clamp(track * (0.6 + 0.6 * streaks) + 0.25 * (1.0 - own) * spots, 0.0, 1.0);
    c = mix(roadLayer(look + 1), c, packed);
    roadFacing = mix(roadFaces2(look + 1), roadFacing, packed);
  }
  else c *= (0.9 + 0.2 * mix(spots, streaks, own)) * (1.0 - 0.12 * track);
  if (roadLook[look + 2].x >= 0.0) {
    float edge = smoothstep(-0.4, 0.0, 0.35 * (spots - 0.5) - vGroundRoad.z);
    if (edge > 0.0) {
      c = mix(c, roadLayer(look + 2), edge);
      roadFacing = mix(roadFacing, roadFaces2(look + 2), edge);
    }
  }
  return c;
}
#endif
`;

const SOFT_DEG = 8; // the builder's blend_slope_deg

// The ground's material for a stage (ng), its meshes having the vertex colours and the groundClass groundColours gives them.
// maps: loadGroundTextures'; roads: {maps, layers: roadLayers' for each style} or null; cover: the land cover map's pixels, or null; props: the material's own (the stencil)
// m from the camera: how far the textures go, for every stage shown (gui/view3d.py)
export const groundFar = { value: 0 };

export function groundMaterial(ng, maps, roads, cover, props) {
  const list = classList(ng),
    looks = [],
    first = [];
  for (const c of list) {
    first.push(new THREE.Vector2(looks.length, c.looks.length));
    looks.push(...c.looks);
  }
  const uniforms = {
    groundMaps: { value: maps.texture },
    groundFlat: { value: list.map((c) => new THREE.Color(c.colour)) },
    groundLooks: { value: new Int32Array(first.flatMap((v) => [v.x, v.y])) },
    groundLook: { value: looks.map((l) => new THREE.Vector3(maps.layers.get(l.texture) ?? -1, l.tile_m, l.saturation)) },
    groundTint: { value: looks.map((l) => new THREE.Vector3(...l.tint)) },
    groundSlopes: { value: new THREE.Vector2(ng.dirt_slope_deg, ng.rock_slope_deg) },
    groundSoft: { value: ng.mixed ? SOFT_DEG : 0 },
    groundPatch: { value: ng.patch_m },
    groundSeed: { value: ng.seed },
    groundFar,
  };
  const at = (name) => list.findIndex((c) => c.name === name);
  const defines = { CLASSES: list.length, LOOKS: looks.length, GRASS: at("grass"), DIRT: at("dirt"), ROCK: at("rock") };
  if (cover) {
    uniforms.groundCover = { value: coverTexture(cover, list) };
    uniforms.groundCoverAt = { value: new THREE.Vector4(...cover.b) };
    defines.GROUND_COVER = "";
  }
  if (roads?.layers.length) {
    const all = roads.layers.flatMap((l) => [0, 1, 2].map((i) => l[i]));
    uniforms.roadMaps = { value: roads.maps.texture };
    uniforms.roadLook = { value: all.map((l) => new THREE.Vector4((l && roads.maps.layers.get(l.texture)) ?? -1, l?.tile_m ?? 1, l?.saturation ?? 1, l?.power ?? 1)) };
    uniforms.roadTint = { value: all.map((l) => new THREE.Vector3(...(l?.tint ?? [1, 1, 1]))) };
    defines.ROADS = roads.layers.length;
    if (roads.faces) {
      uniforms.roadFaces = { value: roads.faces.texture };
      uniforms.roadFace = { value: all.map((l) => (l?.relief && roads.faces.layers.get(l.relief)) ?? -1) };
      defines.ROAD_FACES = "";
    }
  }
  const material = new THREE.MeshLambertMaterial({ vertexColors: true, ...props });
  material.defines = defines;
  material.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = VERTEX + shader.vertexShader.replace("#include <begin_vertex>", "#include <begin_vertex>\nvGroundClass = groundClass; vGroundAt = position; vGroundUp = normal; vGroundSeen = (modelViewMatrix * vec4(position, 1.0)).xyz;\n#ifdef ROADS\nvGroundRoad = groundRoad;\n#endif");
    shader.fragmentShader = FRAGMENT + shader.fragmentShader.replace("#include <color_fragment>", `
#ifdef ROADS
diffuseColor.rgb *= vGroundClass < -2.5 ? roadColour(vColor) : vGroundClass < -1.5 ? vColor : groundColour();
#else
diffuseColor.rgb *= vGroundClass < -1.5 ? vColor : groundColour();
#endif`).replace("#include <normal_fragment_maps>", `
#ifdef ROADS
if (vGroundClass < -2.5) {
  float level = sqrt(max(0.0, 1.0 - dot(roadFacing, roadFacing)));
  normal = normalize(level * normal + mat3(viewMatrix) * vec3(roadFacing.x, 0.0, roadFacing.y));
}
#endif`);
  };
  material.customProgramCacheKey = () => "ground";
  material.addEventListener("dispose", () => uniforms.groundCover?.value.dispose());
  return material;
}
