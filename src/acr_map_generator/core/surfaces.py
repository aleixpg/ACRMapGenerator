"""Road surfaces: the one table of what a stage file may use and what it becomes.

Every surface is one of Assetto Corsa Rally's registered physical materials (`PM_Surface<name>`, listed in the game's
`DA_PhysMaterialsMappingCommon`), named as the game names it. Only the ones a road can be made of are offered: not
`Kerb`, `Metal` or `Special`. See the wiki page "Surfaces" for which stock stages use which and each material's
settings (game version 0.7). Not all of them suit a road: the game's `Concrete` is a kerb (surface type ST_KERB,
double tyre wear), `Cobblestones` has the snow surface type and little else set, and the grasses and `Sand` have
`bIsValidTrack = False`.

For each surface:
- `category`: the game's menu category (Tarmac / Gravel / Snow);
- `call`: the co-driver's pacenote token for driving onto it (the stock Greece stage calls its fine gravel
  `OnGravel`, so both gravels use it);
- `code`: the IR surface code, the name of the collision mesh's material in collision.glb. The three surfaces the
  first stages used keep their DR2-style codes, which the builder's configs also use; the others use the surface name.
- the terrain mesh's material for a road stretch is `road_<name>`.
"""

from __future__ import annotations

from dataclasses import dataclass

PHYSICAL_MATERIALS = "/Game/Data/Gameplay/PhysicalMaterials/"


@dataclass(frozen=True)
class SurfaceInfo:
    name: str
    category: str  # Tarmac, Gravel or Snow
    call: str  # pacenote token
    code: str  # IR surface code (collision mesh material)

    @property
    def material(self) -> str:
        return f"PM_Surface{self.name}"

    @property
    def mesh_material(self) -> str:
        return f"road_{self.name}"


_TABLE = [
    # name              category  call            code
    ("TarmacSmooth", "Tarmac", "OnAsphalt", "TSD+"),
    ("Concrete", "Tarmac", "OnConcrete", "Concrete"),
    ("Cobblestones", "Tarmac", "OnAsphalt", "Cobblestones"),
    ("GravelHard", "Gravel", "OnGravel", "GD0+"),
    ("GravelFine", "Gravel", "OnGravel", "GM0+"),
    ("Sand", "Gravel", "OnGravel", "Sand"),
    ("Rock", "Gravel", "OnGravel", "Rock"),
    ("Grass", "Gravel", "OnGravel", "Grass"),
    ("GrassGreece", "Gravel", "OnGravel", "GrassGreece"),
    ("GrassWales", "Gravel", "OnGravel", "GrassWales"),
    ("GrassFinland", "Gravel", "OnGravel", "GrassFinland"),
    ("SnowSweden", "Snow", "OnSnow", "SnowSweden"),
    ("DeepSnowSweden", "Snow", "OnSnow", "DeepSnowSweden"),
    ("SnowBankSweden", "Snow", "OnSnow", "SnowBankSweden"),
    ("DeepSnowLivigno", "Snow", "OnSnow", "DeepSnowLivigno"),
    ("IceLivigno", "Snow", "OnIce", "IceLivigno"),
]
SURFACES: dict[str, SurfaceInfo] = {n: SurfaceInfo(n, cat, call, code) for n, cat, call, code in _TABLE}
SURFACE_NAMES: tuple[str, ...] = tuple(SURFACES)

# Collision materials besides the road (export/terrain_mesh.py): IR code and ACR physical material
# (the lined ditches of export/roadside.py drive as the verge; their own codes let the builder draw them with their
# lining's texture: [textured] ground_looks in its visuals.toml)
OTHER_MESH_MATERIALS = {
    "verge": ("DB0+", "PM_SurfaceGravelHard"),
    "terrain": ("GRS+", "PM_SurfaceGrass"),
    "ditch_concrete": ("DitchConcrete", "PM_SurfaceGravelHard"),
    "ditch_gravel": ("DitchGravel", "PM_SurfaceGravelHard"),
    # a concrete-lined ditch that drives as what it is: hard and smooth ([roadside] ditch_concrete_hard), drawn as the
    # concrete lining (the builder's ground_look_DitchConcreteHard)
    "ditch_concrete_hard": ("DitchConcreteHard", "PM_SurfaceTarmacSmooth"),
    # bare rock the scenery step found in the point cloud (process/scenery.py rock_lookup; export/stage_ir.py moves the
    # terrain's triangles on it here): drawn by the builder with a rock texture ([textured] ground_look_GroundRock in its
    # visuals.toml), drives as rock
    "ground_rock": ("GroundRock", "PM_SurfaceRock"),
    # the strip of gravel and dirt at the road's edge ([roadside] edge_strip_m: export/terrain_mesh.py verge_edge),
    # drawn as gravel (the builder's ground_look_VergeEdge)
    "verge_edge": ("VergeEdge", "PM_SurfaceGravelHard"),
    # the painted lines on a tarmac road ([road_lines]: export/road_lines.py), drawn as paint (ground_look_RoadLine)
    "road_line": ("RoadLine", "PM_SurfaceTarmacSmooth"),
    # a kerbed island's raised ground ([roundabouts]: export/roundabouts.py), drives hard; drawn as the ground round
    # it (the builder has no look of its own for it)
    "island": ("Island", "PM_SurfaceTarmacSmooth"),
}


def mesh_codes() -> dict[str, str]:
    """Terrain-mesh material -> IR surface code (the default of [export.stage_ir] surfaces)."""
    out = {s.mesh_material: s.code for s in SURFACES.values()}
    out.update({m: code for m, (code, _) in OTHER_MESH_MATERIALS.items()})
    return out


def code_materials() -> dict[str, str]:
    """IR surface code -> ACR physical material, for every code the generator writes (plus ROK+ for overrides)."""
    out = {s.code: s.material for s in SURFACES.values()}
    out.update({code: pm for code, pm in OTHER_MESH_MATERIALS.values()})
    out.setdefault("ROK+", "PM_SurfaceRock")
    return out
