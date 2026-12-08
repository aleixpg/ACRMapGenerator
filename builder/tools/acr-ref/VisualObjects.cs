using System.Numerics;
using System.Text.Json.Nodes;
using static AcrRef.Splines;

namespace AcrRef;

/// Render-only geometry for the DR2 objects, appended to the visuals mesh as one section per class colour, so the
/// driver sees what is solid. Solid = the shapes ObjectColliders kept (the same list that goes into BakedData).
///   - tree trunks: the kept trunk shapes themselves (capsule -> prism, cone, box); with vegetation "crowns" also a
///     small crown octahedron high up, kept clear of the road corridor in plan
///   - other instances with kept shapes: the DR2 render mesh (render/objects.glb, one mesh per template, template-local
///     vertices placed by the instance transform) if it is at most max_mesh_triangles and does not reach into the road
///     corridor beyond what the colliders may, else the kept shapes
///   - (fork extension, IR stages) tree instances whose template names a game mesh in acr_render: that mesh, if at most
///     max_game_mesh_triangles and clear of the road corridor as above, else their trunk shapes
///   - everything not solid (soft vegetation, cloth, light breakables, objects dropped from the road corridor): not
///     drawn; their render bounds are 9-17 m wide but low, so any proxy over them hides the road
///   - (fork extension, IR stages) decor: instances of a template with `decor: true`, an acr_render game mesh and no
///     shapes (ACRMapGenerator's grass clumps, small shrubs): drawn with that mesh, never solid (no collider, not counted
///     as solid), within [objects] max_decor_bytes and the room left in the visuals export (decorRoom; the farthest from
///     the road dropped first, counted in the bytes the export takes, before drawing); one whose mesh reaches
///     into the road corridor as a render mesh may not is dropped, never drawn as a proxy. [objects] decor = false: none
///   - (fork extension, IR stages, [objects] game_mesh_by_reference) game meshes that pass the checks above are placed by
///     reference (GameMeshInstances: components naming the game's mesh in the gameplay cell) instead of being copied
///     here; a mirrored instance (or one a StaticMeshComponent cannot place) is still copied
internal static class VisualObjects
{
    public static readonly string[] Classes = ["trunks", "wood", "metal", "concrete", "rock", "plastic", "other", "soft"];

    static string ClassOf(string wall) => wall switch
    {
        "PM_WallWoodTreeTrunks" => "trunks",
        _ when wall.StartsWith("PM_WallWood") => "wood",
        _ when wall.StartsWith("PM_WallMetal") => "metal",
        "PM_WallConcrete" => "concrete",
        "PM_WallRock" => "rock",
        _ when wall.StartsWith("PM_WallPlastic") => "plastic",
        "PM_WallBush" => "soft",
        _ => "other",
    };

    sealed record Mesh(Vector3[] Pos, uint[] Idx, Vector3 Min, Vector3 Max, Vector2[] Uv, string[] TriMaterial)
    {
        public bool Game { get; init; }          // fork extension: an acr_render game mesh
        public Attr? Own { get; init; }          // fork extension: its own vertex data (per-section materials)
        // fork extension (by reference): the game mesh's path, acr_render.material (null: its own), acr_render.transform,
        // its vertices in the template frame before that transform, and the vertices the copy uses
        public string? GamePath { get; init; }
        public string? GameMaterial { get; init; }
        public Matrix4x4 Place { get; init; } = Matrix4x4.Identity;
        public Vector3[] Raw { get; init; } = [];
        public uint[] Used { get; init; } = [];
    }

    /// fork extension: a game mesh's own vertex data in the template frame (GameMesh.Data, placed by acr_render.transform).
    sealed record Attr(Vector3[] Nrm, Vector3[] Tan, float[] TanSign, Vector2[][] UvExtra, uint[]? Colour);

    /// fork extension: one decor template's instances (seen in the physics bounds) and what became of them.
    sealed class Decor { public int Seen, Drawn, Road, Budget, Heavy, ByRef; public long Triangles, Bytes; public double RoadDepth; }   // fork extension: ByRef

    /// Prefix of the per-DR2-material sections (dr2Materials): "dr2:" + glb material name.
    public const string Dr2Prefix = "dr2:";

    /// Prefix of the sections of game meshes named by a template's acr_render (fork extension): "acr:" + the game
    /// material path the section is drawn with.
    public const string AcrPrefix = "acr:";

    /// dr2Materials (v1.8): render-mesh instances put their triangles of the accepted DR2 materials into one section per
    /// material, with the glb's TEXCOORD_0; everything else stays in the class sections as before.
    /// gameMesh (fork extension, IR stages): templates with `acr_render` {mesh, material, transform} are drawn with that
    /// game static mesh (its own UV0, placed in the template frame by transform) in a section per game material, instead
    /// of their glb render mesh. With `material` null or absent (trees), each section of the mesh is drawn with the mesh's
    /// own material and vertex data (normals, tangents, UV0..UV3, colours); `lod` picks the LOD read (default 0). gameMesh
    /// is (path, lod) -> mesh.
    public static (Dictionary<string, ProcMesh.Section> sections, JsonObject report) Build(
        StageBuild.Ir ir, StageBuild.Placement pl, Toml cfg, ObjectColliders.Result objs, Func<V3, bool> inPhysicsBounds, string vegetation, string? canopies = null,
        Func<string, bool>? dr2Materials = null, Func<string, int, GameMesh.Data>? gameMesh = null, GameMeshInstances? byRef = null,
        long decorRoom = long.MaxValue)   // fork extension: byRef, decorRoom
    {
        int maxMeshTris = (int)cfg.Num("objects", "max_mesh_triangles");
        // fork extension: game meshes (acr_render) have their own per-instance limit; sections whose material matches
        // game_mesh_skip_materials (impostor cards) are not drawn
        int maxGameTris = cfg["objects"].ContainsKey("max_game_mesh_triangles") ? (int)cfg.Num("objects", "max_game_mesh_triangles") : maxMeshTris;
        var skipMats = cfg["objects"].ContainsKey("game_mesh_skip_materials")
            ? cfg.Arr("objects", "game_mesh_skip_materials").Cast<string>().Select(x => new System.Text.RegularExpressions.Regex(x)).ToArray() : [];
        // fork extension: decor templates (`decor: true`, acr_render, no shapes) drawn or not, and their budget in export
        // bytes (decorRoom: what the visuals export has left; the objects drawn before the decor are taken from it below)
        bool decorOn = !cfg["objects"].TryGetValue("decor", out var dcv) || dcv is true || dcv is double dcd && dcd != 0;
        long maxDecorBytes = cfg["objects"].ContainsKey("max_decor_bytes") ? (long)cfg.Num("objects", "max_decor_bytes") : 400_000_000;
        var decor = new SortedDictionary<string, Decor>();
        var decorWithShapes = new JsonArray();
        int sides = (int)cfg.Num("objects", "prism_sides");
        var sec = Classes.ToDictionary(c => c, _ => new ProcMesh.Section());
        var counts = Classes.ToDictionary(c => c, _ => 0);

        var meshes = new Dictionary<string, Mesh>();
        foreach (var g in new Glb(Path.Combine(ir.Dir, "render", "objects.glb")).Primitives(withUv: dr2Materials is not null).GroupBy(p => p.Mesh))
        {
            var pos = new List<Vector3>(); var idx = new List<uint>(); var uv = new List<Vector2>(); var triMat = new List<string>();
            foreach (var p in g)
            {
                uint b = (uint)pos.Count;
                for (int i = 0; i < p.Positions.Length; i += 3) pos.Add(new Vector3(p.Positions[i], p.Positions[i + 1], p.Positions[i + 2]));
                var t0 = p.Uv.Length > 0 ? p.Uv[0] : null;
                for (int i = 0; i < p.Positions.Length / 3; i++) uv.Add(t0 is null ? Vector2.Zero : new Vector2(t0[i * 2], t0[i * 2 + 1]));
                idx.AddRange(p.Indices.Select(i => i + b));
                triMat.AddRange(Enumerable.Repeat(p.Material, p.Indices.Length / 3));
                if (dr2Materials is not null && dr2Materials(p.Material)) sec.TryAdd(Dr2Prefix + p.Material, new ProcMesh.Section());
            }
            var mn = new Vector3(float.MaxValue); var mx = new Vector3(float.MinValue);
            foreach (var v in pos) { mn = Vector3.Min(mn, v); mx = Vector3.Max(mx, v); }
            meshes[g.Key] = new Mesh(pos.ToArray(), idx.ToArray(), mn, mx, uv.ToArray(), triMat.ToArray());
        }
        int dr2Tris = 0, dr2Instances = 0;

        var kept = objs.Kept.GroupBy(s => s.Instance).ToDictionary(g => g.Key, g => g.ToList());
        var stage = JsonNode.Parse(File.ReadAllText(Path.Combine(ir.Dir, "stage.json")))!["objects"]!;
        var templates = stage["templates"]!.AsObject();
        var gameMeshes = new JsonObject();
        foreach (var (tname, tpl) in templates)
        {
            // fork extension: decor; with shapes the flag is ignored (the template is drawn as any other)
            if (tpl?["decor"] is JsonValue dfv && dfv.TryGetValue<bool>(out var df) && df)
            {
                if (tpl["bodies"]?.AsArray().Any(b => b?["shapes"]?.AsArray().Count > 0) == true) decorWithShapes.Add(tname);
                else
                {
                    decor[tname] = new Decor();
                    if (!decorOn) continue;   // its game mesh is not read
                }
            }
            if (gameMesh is null || tpl?["acr_render"] is not JsonObject ar) continue;
            var path = ar["mesh"]!.GetValue<string>();
            var mat = ar["material"] is JsonValue mv ? mv.GetValue<string>() : null;   // fork extension: null / absent = the mesh's own
            int lod = ar["lod"] is JsonValue lv ? lv.GetValue<int>() : 0;               // fork extension
            var d = gameMesh(path, lod);
            var place = ObjectColliders.Trs(ar["transform"]);
            var pos = d.Pos.Select(p => Vector3.Transform(p, place)).ToArray();
            if (place.GetDeterminant() < 0) throw new InvalidDataException($"{tname}: acr_render.transform mirrors (determinant < 0); use a rotation");
            var idx = d.Idx; string[] triMat; Attr? own = null; string with;
            if (mat is not null)
            {
                triMat = Enumerable.Repeat(AcrPrefix + mat, d.Idx.Length / 3).ToArray();
                with = mat;
            }
            else
            {
                // fork extension: one section per mesh section, in its own material; skipped sections are left out
                var keepIdx = new List<uint>(); var keepMat = new List<string>(); var used = new List<string>(); var skipped = new List<string>();
                foreach (var ms in d.Sections)
                {
                    if (ms.Material is null || skipMats.Any(r => r.IsMatch(ms.Material))) { skipped.Add($"{ms.Material ?? $"material {ms.MaterialIndex} (none)"}: {ms.NumTriangles} triangles"); continue; }
                    for (int t = 0; t < ms.NumTriangles; t++) for (int k = 0; k < 3; k++) keepIdx.Add(d.Idx[ms.FirstIndex + 3 * t + k]);
                    keepMat.AddRange(Enumerable.Repeat(AcrPrefix + ms.Material, ms.NumTriangles));
                    used.Add($"{ms.Material} ({ms.NumTriangles} triangles)");
                }
                if (keepIdx.Count == 0)   // e.g. a LOD of impostor cards only: the template keeps its glb mesh / trunk shapes
                {
                    gameMeshes[tname] = $"{path} LOD{d.Lod} of {d.LodCount}: nothing to draw ({string.Join("; ", skipped)}), not used";
                    continue;
                }
                idx = keepIdx.ToArray(); triMat = keepMat.ToArray();
                Matrix4x4.Invert(place, out var inv);
                var nrmM = Matrix4x4.Transpose(inv);
                static Vector3 Unit(Vector3 v) => v.LengthSquared() > 0 ? Vector3.Normalize(v) : v;
                own = new Attr(d.Nrm.Select(n => Unit(Vector3.TransformNormal(n, nrmM))).ToArray(), d.Tan.Select(t => Unit(Vector3.TransformNormal(t, place))).ToArray(),
                               d.TanSign, d.UvExtra, d.Colour);
                with = $"its own materials: {string.Join(", ", used)}" + (skipped.Count > 0 ? $"; not drawn: {string.Join(", ", skipped)}" : "")
                       + $"; LOD{d.Lod} of {d.LodCount}, {d.UvChannels} UV channels (UV0..UV3 kept), {(d.Colour is null ? "no vertex colours" : "vertex colours")}"
                       + $", binormal sign -1 on {idx.Distinct().Count(i => d.TanSign[i] < 0)} of {idx.Distinct().Count()} vertices";
            }
            var mn = new Vector3(float.MaxValue); var mx = new Vector3(float.MinValue);
            foreach (var i in idx) { mn = Vector3.Min(mn, pos[i]); mx = Vector3.Max(mx, pos[i]); }
            meshes[tname] = new Mesh(pos, idx, mn, mx, d.Uv, triMat)
            {
                Game = true, Own = own, GamePath = path, GameMaterial = mat, Place = place, Raw = d.Pos, Used = idx.Distinct().ToArray(),   // fork extension: by reference
            };
            foreach (var key in triMat.Distinct()) sec.TryAdd(key, new ProcMesh.Section());
            gameMeshes[tname] = $"{path} ({idx.Length / 3} triangles, {mx.X - mn.X:0.00} x {mx.Y - mn.Y:0.00} x {mx.Z - mn.Z:0.00} m in the template frame) with {with}";
        }
        var treeClasses = cfg.Arr("objects", "tree_shape_classes").Cast<string>().ToHashSet();
        int instances = 0, outside = 0, noMesh = 0, meshInstances = 0, proxyInstances = 0, notSolid = 0, treeInstances = 0;
        int alignChecked = 0, misaligned = 0, crownsDrawn = 0, crownsDropped = 0;
        int gameTrees = 0, gameTreesTooHeavy = 0, gameTreesOnRoad = 0;   // fork extension
        var perTemplate = new SortedDictionary<string, string>();
        bool crowns = vegetation switch { "none" => false, "crowns" => true, _ => throw new ArgumentException($"vegetation must be none or crowns, not {vegetation}") };
        double overhang = cfg.Num("objects", "overhang_height_m") * 100;
        double meshPenLimit = objs.Probe.MaxPen + cfg.Num("objects", "road_overlap_tolerance_m") * 100;
        double maxOverBounds = cfg.Num("objects", "max_extent_over_bounds");
        var fallbacks = new SortedDictionary<string, (int n, double depth)>();
        bool Fallback(string t, double d) { var f = fallbacks.GetValueOrDefault(t); fallbacks[t] = (f.n + 1, Math.Max(f.depth, d)); return false; }
        var extents = new List<(string template, string id, double ext, double bounds)>();
        var canopyMode = canopies ?? (cfg["objects"].TryGetValue("canopies", out var cm) && cm is string cms ? cms : "clip");
        if (canopyMode is not ("clip" or "apex" or "full" or "none")) throw new ArgumentException($"[objects] canopies must be clip, apex, full or none, not {canopyMode}");
        double canopyClip = cfg.Num("objects", "canopy_clip_height_m") * 100, minFill = cfg.Num("objects", "shape_min_fill");
        double canopyMaxRadius = canopyMode == "apex" ? cfg.Num("objects", "canopy_max_span_m") * 100 / 2 * 0.98 : double.MaxValue;
        int canopiesClipped = 0, canopiesHidden = 0, shapesCompared = 0;
        double worstOutside = 0, worstFill = 1;
        var shapeMismatches = new List<string>();
        var canopyColliderTops = new List<double>();
        var canopySpans = new List<(double span, string who)>();
        var flareSpans = new List<(double span, string who)>();
        static string Dims(Vector3 a, Vector3 b) => $"{(b.X - a.X) / 100:0.0} x {(b.Y - a.Y) / 100:0.0} x {(b.Z - a.Z) / 100:0.0} m";

        V3 Ue(Vector3 dr2) => pl.ToUe([dr2.X, dr2.Y, dr2.Z]);
        var decorDraw = new List<(string tname, Mesh mesh, Matrix4x4 m, V3 at, string id)>();   // fork extension
        // fork extension: a game mesh instance placed by reference (GameMeshInstances) instead of copied; the copy it
        // replaces is compared with the matrix on the mesh's own vertices (handedness, frames)
        var byRefTemplates = new SortedDictionary<string, int>();
        bool ByRef(Mesh mesh, Matrix4x4 m, string tname, string id)
        {
            if (byRef is null || mesh.GamePath is null) return false;
            var M = GameMeshInstances.UeMatrix(mesh.Place * m, Ue);
            if (!byRef.TryAdd(mesh.GamePath, mesh.GameMaterial, tname, id, M, out _)) return false;
            foreach (var i in mesh.Used)
            {
                var r = mesh.Raw[i];
                var dev = (Ue(Vector3.Transform(mesh.Pos[i], m)) - GameMeshInstances.Apply(M, r.X * 100, r.Z * 100, r.Y * 100)).Length;
                if (dev > byRef.MaxVertexDeviationCm) byRef.MaxVertexDeviationCm = dev;
            }
            byRefTemplates[tname] = byRefTemplates.GetValueOrDefault(tname) + 1;
            return true;
        }

        foreach (var inst in stage["instances"]!.AsArray())
        {
            instances++;
            var tname = inst!["template"]!.GetValue<string>();
            var m = ObjectColliders.Trs(inst["transform"]);
            var origin = Vector3.Transform(Vector3.Zero, m);
            if (!inPhysicsBounds(pl.ToPhysics(origin.X, origin.Y, origin.Z))) { outside++; continue; }
            meshes.TryGetValue(tname, out var mesh);
            // fork extension: decor is collected here and drawn after the loop, within its byte budget; without a game
            // mesh (not --visuals-textured, or nothing left to draw) it is not drawn (reported per template)
            if (decor.TryGetValue(tname, out var dc))
            {
                dc.Seen++;
                if (!decorOn || mesh is not { Game: true }) continue;
                if (mesh.Idx.Length / 3 > maxGameTris) { dc.Heavy++; continue; }
                if (MeshDepth(mesh, m, Ue, objs.Probe, overhang) is var dd && dd > meshPenLimit) { dc.Road++; dc.RoadDepth = Math.Max(dc.RoadDepth, dd); continue; }
                decorDraw.Add((tname, mesh, m, Ue(origin), inst["id"]!.GetValue<string>()));
                continue;
            }
            var shapes = kept.GetValueOrDefault(inst["id"]!.GetValue<string>()) ?? [];
            bool tree = shapes.Any(s => s.Material == "PM_WallWoodTreeTrunks") || templates[tname]?["bodies"]?.AsArray()
                .SelectMany(b => b!["shapes"]!.AsArray()).Any(s => treeClasses.Contains(s!["shape_class"]?.GetValue<string>() ?? "")) == true;

            // solid bush colliders (PM_WallBush): soft vegetation is not drawn (v1.4); the colliders stay in BakedData. Drawn they were up to 3M triangles of bushes.
            if (!tree && shapes.Count > 0 && shapes.All(s => ClassOf(s.Material) == "soft"))
            {
                notSolid++; perTemplate.TryAdd(tname, "bush collider: not drawn"); continue;
            }
            var before = sec.ToDictionary(kv => kv.Key, kv => kv.Value.Pos.Count);
            double baseZ = Ue(origin).Z;
            void DrawShape(ObjectColliders.Shape s)
            {
                var target = sec[ClassOf(s.Material)];
                int from = target.Pos.Count;
                bool canopy = IsCanopy(s);
                if (canopy && canopyMode == "none") { canopiesHidden++; return; }
                if (canopy && canopyMode is "clip" or "apex")
                {
                    if (!AddClippedCone(target, s, baseZ + canopyClip, canopyMode == "apex", canopyMaxRadius)) { canopiesHidden++; return; }
                    canopiesClipped++;
                }
                else AddShape(target, s, sides, pl);
                // drawn vs collider: inside the collider's analytic bounds; unclipped at least min_fill of them per axis
                var (cmn, cmx) = ColliderBounds(s);
                var lo = new Vector3(float.MaxValue); var hi = new Vector3(float.MinValue);
                for (int i = from; i < target.Pos.Count; i++) { lo = Vector3.Min(lo, target.Pos[i]); hi = Vector3.Max(hi, target.Pos[i]); }
                double outBy = Math.Max(Math.Max(Math.Max(cmn.X - lo.X, hi.X - cmx.X), Math.Max(cmn.Y - lo.Y, hi.Y - cmx.Y)), Math.Max(cmn.Z - lo.Z, hi.Z - cmx.Z));
                double fill = canopy && canopyMode is "clip" or "apex" ? 1 : Math.Min(Math.Min((hi.X - lo.X) / Math.Max(1, cmx.X - cmn.X), (hi.Y - lo.Y) / Math.Max(1, cmx.Y - cmn.Y)),
                                                                       (hi.Z - lo.Z) / Math.Max(1, cmx.Z - cmn.Z));
                shapesCompared++;
                if (outBy > 2 || fill < minFill)
                    shapeMismatches.Add($"{s.Template} {s.Instance} {s.Kind}: drawn {Dims(lo, hi)} vs collider {Dims(cmn, cmx)} (outside by {outBy:0} cm, fill {fill:0.00})");
                worstOutside = Math.Max(worstOutside, outBy); worstFill = Math.Min(worstFill, fill);
                if (canopy) canopyColliderTops.Add(cmx.Z - baseZ);
                if (canopy && canopyMode is "clip" or "apex") canopySpans.Add((Math.Max(hi.X - lo.X, hi.Y - lo.Y), $"{s.Template} {s.Instance}"));
                if (!canopy && s.MeshPhysics is { Count: > 1 }) flareSpans.Add((Math.Max(Math.Max(hi.X - lo.X, hi.Y - lo.Y), hi.Z - lo.Z), $"{s.Template} {s.Instance}"));
            }
            // fork extension: a game mesh (acr_render) is drawn if within max_game_mesh_triangles and clear of the road
            // corridor (as render meshes); a tree whose game mesh is not drawn falls back to its trunk shapes
            bool gameOk = false;
            if (shapes.Count > 0 && mesh is { Game: true })
            {
                if (mesh.Idx.Length / 3 > maxGameTris) { if (tree) gameTreesTooHeavy++; }
                else if (MeshDepth(mesh, m, Ue, objs.Probe, overhang) is var gd && (gd <= meshPenLimit || Fallback(tname, gd))) gameOk = true;
                else if (tree) gameTreesOnRoad++;
            }
            if (tree && shapes.Count > 0 && !gameOk)
            {
                treeInstances++;
                foreach (var s in shapes) DrawShape(s);
                counts["trunks"]++;
                string crown = "no crown";
                if (crowns && mesh is not null)
                {
                    if (Crown(mesh, m, Ue, objs.Probe.Road, cfg) is { } box) { AddOctahedron(sec["soft"], box); counts["soft"]++; crownsDrawn++; crown = "small crown"; }
                    else crownsDropped++;
                }
                perTemplate.TryAdd(tname, $"tree: trunk shapes, {crown}" + (mesh is { Game: true } ? $" (game mesh: {(mesh.Idx.Length / 3 > maxGameTris ? $"{mesh.Idx.Length / 3} triangles > {maxGameTris}" : "reaches into the road corridor")})" : ""));   // fork extension
            }
            else if (shapes.Count > 0 && mesh is not null && (gameOk || !mesh.Game && mesh.Idx.Length / 3 <= maxMeshTris   // fork extension: gameOk
                     && MeshDepth(mesh, m, Ue, objs.Probe, overhang) is var depth && (depth <= meshPenLimit || Fallback(tname, depth))))
            {
                meshInstances++;
                if (tree) gameTrees++;   // fork extension
                var cls = shapes.GroupBy(s => ClassOf(s.Material)).OrderByDescending(g => g.Count()).First().Key;
                // fork extension: a game mesh (acr_render) goes into its game material sections (one, or one per mesh section)
                if (mesh.Game)
                {
                    if (!ByRef(mesh, m, tname, inst["id"]!.GetValue<string>()))   // fork extension: by reference, else copied
                    {
                        AddMeshSplit(t => sec[mesh.TriMaterial[t]], _ => false, mesh, m, Ue);
                        foreach (var key in mesh.TriMaterial.Distinct().Skip(1)) counts[key] = counts.GetValueOrDefault(key) + 1;
                        cls = mesh.TriMaterial[0];
                    }
                    else cls = "";
                }
                else if (dr2Materials is null) AddMesh(sec[cls], mesh, m, pl, Ue);
                else
                {
                    int n = AddMeshSplit(t => sec.GetValueOrDefault(Dr2Prefix + mesh.TriMaterial[t]) ?? sec[cls], t => sec.ContainsKey(Dr2Prefix + mesh.TriMaterial[t]), mesh, m, Ue);
                    dr2Tris += n; if (n > 0) dr2Instances++;
                }
                var (bmn, bmx) = WorldBox(mesh.Min, mesh.Max, m, Ue);
                foreach (var s in shapes)
                {
                    var ctr = s.Box?.Center ?? s.Capsule?.Center ?? s.FootprintUe.Aggregate((a, b) => a + b) * (1.0 / s.FootprintUe.Count);
                    alignChecked++;
                    if (ctr.X < bmn.X - 100 || ctr.X > bmx.X + 100 || ctr.Y < bmn.Y - 100 || ctr.Y > bmx.Y + 100 || ctr.Z < bmn.Z - 100 || ctr.Z > bmx.Z + 100)
                        misaligned++;
                }
                if (cls.Length > 0) counts[cls] = counts.GetValueOrDefault(cls) + 1;   // fork extension: cls can be an acr: section, "" by reference
                perTemplate.TryAdd(tname, (tree ? "tree: game " : "") + $"render mesh ({mesh.Idx.Length / 3} triangles), {(mesh.Game ? string.Join(", ", mesh.TriMaterial.Distinct()) : cls)}");
            }
            else if (shapes.Count > 0)
            {
                proxyInstances++;
                foreach (var s in shapes) { DrawShape(s); counts[ClassOf(s.Material)]++; }
                perTemplate.TryAdd(tname, mesh is null ? "kept shapes (no render mesh)"
                    : mesh.Idx.Length / 3 > (mesh.Game ? maxGameTris : maxMeshTris) ? $"kept shapes (render mesh {mesh.Idx.Length / 3} triangles > {(mesh.Game ? maxGameTris : maxMeshTris)})"   // fork extension: game meshes' limit
                    : "kept shapes (render mesh reaches into the road corridor)");
            }
            else if (mesh is not null)
            {
                notSolid++;
                perTemplate.TryAdd(tname, "not solid: not drawn");
            }
            else noMesh++;

            // drawn plan extent of this instance, against its DR2 render bounds
            var dmn = new Vector3(float.MaxValue); var dmx = new Vector3(float.MinValue);
            foreach (var (cls, s) in sec)
                for (int i = before[cls]; i < s.Pos.Count; i++) { dmn = Vector3.Min(dmn, s.Pos[i]); dmx = Vector3.Max(dmx, s.Pos[i]); }
            if (dmn.X <= dmx.X)
            {
                double ext = Math.Max(dmx.X - dmn.X, dmx.Y - dmn.Y) / 100;
                double bounds = double.NaN;
                if (mesh is not null) { var (bmn, bmx) = WorldBox(mesh.Min, mesh.Max, m, Ue); bounds = Math.Max(bmx.X - bmn.X, bmx.Y - bmn.Y) / 100; }
                extents.Add((tname, inst["id"]!.GetValue<string>(), ext, bounds));
            }
        }
        // fork extension: decor within max_decor_bytes and the room the visuals export has left after the objects drawn
        // above (decorRoom: the cell's 2 GiB less the ground, road and vista, Visuals); over it, the instances farthest from
        // the road edges are dropped (clearance to the gate edges at the instance origin, then IR order). An instance's
        // bytes are counted before it is drawn (DrawBytes); drawn by template, so each one's export bytes are reported
        // (ProcMesh.VertexBytes, + 4 per index); the sections' other content is already in.
        var drawBytes = new Dictionary<Mesh, long>();
        long DrawBytes(Mesh mesh)
        {
            if (drawBytes.TryGetValue(mesh, out var b)) return b;
            var used = new HashSet<(string, uint)>();   // AddMeshSplit: each section its own copy of the vertices it uses
            Vector2 Extra(int k, uint i) => mesh.Own?.UvExtra[k][i] ?? Vector2.Zero;
            for (int t = 0; t + 2 < mesh.Idx.Length; t += 3)
            {
                var (p0, p1, p2) = (mesh.Pos[mesh.Idx[t]], mesh.Pos[mesh.Idx[t + 1]], mesh.Pos[mesh.Idx[t + 2]]);
                if (Vector3.Cross(p1 - p0, p2 - p0).LengthSquared() == 0) continue;   // not drawn (AddMeshSplit)
                b += 12;
                for (int k = 0; k < 3; k++)
                    if (mesh.Idx[t + k] is var i && used.Add((mesh.TriMaterial[t / 3], i)))
                        b += ProcMesh.VertexSize(mesh.Uv[i], Extra(0, i), Extra(1, i), Extra(2, i));
            }
            return drawBytes[mesh] = b;
        }
        long objBytes = sec.Values.Where(s => s.Idx.Count > 0).Sum(ProcMesh.SectionBytes);
        long decorBudget = Math.Max(0, Math.Min(maxDecorBytes, decorRoom - objBytes));
        // fork extension (by reference): an instance placed by reference costs the export nothing, so it is decided first
        // (IR order) and only the copied instances share the budget; one placed by reference is never dropped
        var refd = decorDraw.Select(x => ByRef(x.mesh, x.m, x.tname, x.id)).ToList();
        long Cost(int i) => refd[i] ? 0 : DrawBytes(decorDraw[i].mesh);
        long decorWanted = Enumerable.Range(0, decorDraw.Count).Sum(Cost);
        if (decorWanted > decorBudget)
        {
            double Clear(V3 q) => objs.Probe.Road.QueryNear(q.X, q.Y).clearance is var c && c < double.MaxValue ? c : objs.Probe.Road.Query(q.X, q.Y).clearance;
            long sum = 0; bool full = false;
            var keep = new HashSet<int>();
            foreach (var (x, i) in decorDraw.Select((x, i) => (x, i)).OrderBy(t => Clear(t.x.at)).ThenBy(t => t.i))
            {
                if (refd[i]) { keep.Add(i); continue; }
                long bytes = Cost(i);
                if (full || sum + bytes > decorBudget) { full = true; decor[x.tname].Budget++; continue; }
                sum += bytes; keep.Add(i);
            }
            refd = refd.Where((_, i) => keep.Contains(i)).ToList();
            decorDraw = decorDraw.Where((_, i) => keep.Contains(i)).ToList();
        }
        var decorKeys = new Dictionary<Mesh, string[]>();
        foreach (var g in decorDraw.Select((x, i) => (x, byRefd: refd[i])).GroupBy(t => t.x.tname))
        {
            var start = sec.ToDictionary(kv => kv.Key, kv => (v: kv.Value.Pos.Count, i: kv.Value.Idx.Count));
            var dc = decor[g.Key];
            foreach (var ((_, mesh, m, _, _), byRefd) in g)
            {
                dc.Drawn++; dc.Triangles += mesh.Idx.Length / 3;
                if (byRefd) { dc.ByRef++; continue; }   // fork extension: placed by reference above
                AddMeshSplit(t => sec[mesh.TriMaterial[t]], _ => false, mesh, m, Ue);
                if (!decorKeys.TryGetValue(mesh, out var keys)) decorKeys[mesh] = keys = mesh.TriMaterial.Distinct().ToArray();
                foreach (var key in keys) counts[key] = counts.GetValueOrDefault(key) + 1;
            }
            dc.Bytes = sec.Sum(kv => ProcMesh.VertexBytes(kv.Value, start[kv.Key].v, kv.Value.Pos.Count) + 4L * (kv.Value.Idx.Count - start[kv.Key].i));
        }

        // kept colliders above car height over the road (ObjectColliders only checks the car-height band)
        var overhead = new JsonArray();
        foreach (var s in objs.Kept)
        {
            double d = Math.Max(s.FootprintUe.Max(q => objs.Probe.Depth(q, s.FootprintRadius, objs.Probe.HMax, overhang)),
                                ShapeDepth(s, objs.Probe, objs.Probe.HMax, overhang));
            if (d <= meshPenLimit) continue;
            var lo = s.FootprintUe.Min(q => q.Z - objs.Probe.Road.QueryNear(q.X, q.Y).z) - s.FootprintRadius;
            var c = s.FootprintUe.Aggregate((a, b) => a + b) * (1.0 / s.FootprintUe.Count);
            double reach = s.FootprintUe.Max(q => (q - c).Length) + s.FootprintRadius;
            overhead.Add(new JsonObject
            {
                ["what"] = $"{s.Template} {s.Instance} {s.Kind} {s.Material}: {d / 100:0.0} m into the corridor, lowest {lo / 100:0.0} m above the centreline",
                ["at_cm"] = new JsonArray(Math.Round(c.X), Math.Round(c.Y), Math.Round(c.Z)), ["reach_cm"] = Math.Ceiling(reach),
            });
        }
        var largest = extents.OrderByDescending(x => x.ext).Take(8).ToList();
        var overBounds = extents.Where(x => !double.IsNaN(x.bounds) && x.ext > x.bounds * maxOverBounds + 1).ToList();

        foreach (var s in sec.Values)
            for (int i = 0; i < s.Nrm.Count; i++) s.Nrm[i] = s.Nrm[i] == Vector3.Zero ? Vector3.UnitZ : Vector3.Normalize(s.Nrm[i]);
        var r = new JsonObject
        {
            ["instances"] = instances, ["outside_physics_bounds"] = outside, ["trees"] = treeInstances,
            // fork extension: trees drawn with their acr_render game mesh (not counted in "trees", which are trunk shapes),
            // and those that fell back to trunk shapes
            ["trees_game_mesh"] = gameTrees, ["trees_game_mesh_too_heavy"] = gameTreesTooHeavy, ["trees_game_mesh_on_road"] = gameTreesOnRoad,
            ["vegetation"] = vegetation,
            ["render_mesh_instances"] = meshInstances, ["shape_proxy_instances"] = proxyInstances,
            ["not_solid_not_drawn"] = notSolid,
            ["crowns_drawn"] = crownsDrawn, ["crowns_dropped"] = crownsDropped,
            ["render_mesh_road_fallback"] = new JsonObject(fallbacks.Select(kv => KeyValuePair.Create(kv.Key,
                (JsonNode?)$"{kv.Value.n} (render mesh {kv.Value.depth / 100:0.00} m into the corridor -> shapes)"))),
            ["without_render_mesh_or_shapes"] = noMesh,
            ["canopies"] = $"{canopyMode}: {canopiesClipped} drawn up to {canopyClip / 100:0.#} m above the tree base, {canopiesHidden} not drawn"
                           + (canopyColliderTops.Count > 0 ? $"; their colliders (kept, DR2 sizes) reach {canopyColliderTops.Average() / 100:0.0} m above the base on average, {canopyColliderTops.Max() / 100:0.0} m max" : ""),
            ["canopy_drawn_span"] = canopySpans.Count == 0 ? null : new JsonObject
            {
                ["max_m"] = Math.Round(canopySpans.Max(x => x.span) / 100, 2),
                ["over_1_5_m"] = canopySpans.Count(x => x.span > 150),
                ["over_3_m"] = canopySpans.Count(x => x.span > 300),
                ["widest"] = new JsonArray(canopySpans.OrderByDescending(x => x.span).Take(5).Select(x => (JsonNode)$"{x.who}: {x.span / 100:0.0} m").ToArray()),
            },
            ["other_cones_drawn_whole"] = new JsonObject
            {
                ["count"] = flareSpans.Count,
                ["max_m"] = flareSpans.Count == 0 ? 0 : Math.Round(flareSpans.Max(x => x.span) / 100, 2),
                ["over_1_5_m"] = flareSpans.Count(x => x.span > 150),
                ["widest"] = new JsonArray(flareSpans.OrderByDescending(x => x.span).Take(5).Select(x => (JsonNode)$"{x.who}: {x.span / 100:0.0} m").ToArray()),
            },
            ["shapes_vs_colliders"] = new JsonObject
            {
                ["compared"] = shapesCompared, ["mismatches"] = shapeMismatches.Count,
                ["max_outside_collider_cm"] = Math.Round(worstOutside, 1), ["min_fill"] = Math.Round(worstFill, 3),
                ["first"] = new JsonArray(shapeMismatches.Take(10).Select(x => (JsonNode)x).ToArray()),
            },
            ["colliders_overhead_in_corridor"] = overhead,
            ["largest_extent_m"] = largest.Count > 0 ? Math.Round(largest[0].ext, 2) : 0,
            ["largest"] = new JsonArray(largest.Select(x => (JsonNode)$"{x.template} {x.id}: {x.ext:0.0} m (DR2 bounds {x.bounds:0.0} m)").ToArray()),
            ["over_bounds"] = overBounds.Count,
            ["over_bounds_first"] = new JsonArray(overBounds.Take(8).Select(x => (JsonNode)$"{x.template} {x.id}: {x.ext:0.0} m vs bounds {x.bounds:0.0} m").ToArray()),
            ["collider_centres_checked_against_render_bounds"] = alignChecked,
            ["collider_centres_outside_render_bounds_plus_1m"] = misaligned,
            ["solid_instances_drawn"] = treeInstances + meshInstances + proxyInstances,   // game-mesh trees are in meshInstances
            ["solid_instances_total"] = objs.Kept.Select(s => s.Instance).Distinct().Count(),
            ["sections"] = new JsonObject(Classes.Where(c => sec[c].Idx.Count > 0).Select(c => KeyValuePair.Create(c,
                (JsonNode?)$"{counts[c]} objects, {sec[c].Pos.Count} vertices, {sec[c].Idx.Count / 3} triangles"))),
            ["triangles"] = sec.Values.Sum(s => s.Idx.Count / 3),
            ["dr2_material_sections"] = dr2Materials is null ? null : new JsonObject
            {
                ["sections"] = sec.Count(kv => kv.Key.StartsWith(Dr2Prefix) && kv.Value.Idx.Count > 0),
                ["instances"] = dr2Instances, ["triangles"] = dr2Tris,
            },
            ["templates"] = new JsonObject(perTemplate.Select(kv => KeyValuePair.Create(kv.Key, (JsonNode?)kv.Value))),
            ["game_meshes"] = gameMeshes.Count == 0 ? null : gameMeshes,
            ["game_mesh_sections"] = new JsonObject(sec.Where(kv => kv.Key.StartsWith(AcrPrefix) && kv.Value.Idx.Count > 0).Select(kv => KeyValuePair.Create(kv.Key,
                (JsonNode?)$"{counts.GetValueOrDefault(kv.Key)} objects, {kv.Value.Pos.Count} vertices, {kv.Value.Idx.Count / 3} triangles"))),
        };
        // fork extension: game meshes placed by reference (GameMeshInstances), per template; Visuals adds the components.
        // Only with the switch on, so a report built without it is unchanged.
        if (byRef is not null)
            r["by_reference"] = new JsonObject
            {
                ["placed"] = byRef.Summary(),
                ["templates"] = new JsonObject(byRefTemplates.Select(kv => KeyValuePair.Create(kv.Key, (JsonNode?)kv.Value))),
            };
        if (decor.Count > 0 || decorWithShapes.Count > 0)   // fork extension: decor (in game_mesh_sections too, not in the solid counts)
        {
            long bytes = decor.Values.Sum(d => d.Bytes);
            r["decor"] = decorOn ? $"drawn, at most {decorBudget} export bytes" + (decorBudget < maxDecorBytes ? " (the room left in the visuals export)" : "")
                                 : "off ([objects] decor = false): not drawn";
            r["decor_budget_bytes"] = decorBudget;
            r["decor_instances"] = decor.Values.Sum(d => d.Drawn);
            r["decor_triangles"] = decor.Values.Sum(d => d.Triangles);
            r["decor_dropped_budget"] = decor.Values.Sum(d => d.Budget);
            r["decor_dropped_road"] = decor.Values.Sum(d => d.Road);
            r["decor_dropped_too_heavy"] = decor.Values.Sum(d => d.Heavy);
            r["decor_not_drawn_off"] = decorOn ? 0 : decor.Values.Sum(d => d.Seen);
            r["decor_without_game_mesh"] = decorOn ? decor.Where(kv => !meshes.TryGetValue(kv.Key, out var dm) || !dm.Game).Sum(kv => kv.Value.Seen) : 0;
            r["decor_export_bytes"] = bytes;
            r["decor_ignored_with_shapes"] = decorWithShapes;
            r["decor_templates"] = new JsonObject(decor.Select(kv =>
            {
                var (t, d) = (kv.Key, kv.Value);
                var gm = meshes.GetValueOrDefault(t);
                string what = !decorOn ? $"{d.Seen} instances, not drawn (decor off)"
                    : gm is not { Game: true } ? $"{d.Seen} instances, not drawn: no game mesh ({(gameMesh is null ? "acr_render needs --visuals-textured 1, IR stages" : "nothing to draw, see game_meshes")})"
                    : $"{gm.Idx.Length / 3} triangles each: {d.Seen} instances, {d.Drawn} drawn{(d.ByRef > 0 ? $" ({d.ByRef} by reference)" : "")} ({d.Triangles} triangles, {d.Bytes} export bytes"
                      + (d.Drawn > 0 ? $", {d.Bytes / d.Drawn} per instance" : "") + $"), {d.Road} dropped on the road"
                      + (d.Road > 0 ? $" (up to {d.RoadDepth / 100:0.00} m into the corridor)" : "") + $", {d.Budget} over the decor budget"
                      + (d.Heavy > 0 ? $", {d.Heavy} over max_game_mesh_triangles" : "");
                return KeyValuePair.Create(t, (JsonNode?)what);
            }));
        }
        return (sec, r);
    }

    /// Deepest reach of a collider shape's hull (as drawn) into the road corridor within [hMin, hMax] over road surface.
    /// Footprint samples alone miss leaning cones and boxes whose corners are below and above the band.
    public static double ShapeDepth(ObjectColliders.Shape sh, RoadProbe probe, double hMin, double hMax)
    {
        var s = new ProcMesh.Section();
        AddShape(s, sh, 8, null!);
        double best = 0;
        for (int t = 0; t + 2 < s.Idx.Count; t += 3)
        {
            V3 P(int k) { var v = s.Pos[(int)s.Idx[t + k]]; return new(v.X, v.Y, v.Z); }
            best = Math.Max(best, probe.TriangleDepth(P(0), P(1), P(2), 50, hMin, hMax));
        }
        return best;
    }

    /// Kept collider shape in UE cm: box (full extents along the rotator axes), capsule as an n-sided prism over its full
    /// length along local Y, cone from its physics vertices.
    static void AddShape(ProcMesh.Section s, ObjectColliders.Shape sh, int sides, StageBuild.Placement pl)
    {
        if (sh.Box is { } b)
        {
            var (ax, ay, az) = ObjectColliders.RotationAxes(b.Rot[0], b.Rot[1], b.Rot[2]);
            var c = b.Center;
            var corners = new List<V3>();
            foreach (var (i, j, k) in new[] { (-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1), (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1) })
                corners.Add(c + ax * (i * b.X / 2) + ay * (j * b.Y / 2) + az * (k * b.Z / 2));
            AddHull(s, corners, [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)], c);
        }
        else if (sh.Capsule is { } cp)
        {
            var (ax, ay, az) = ObjectColliders.RotationAxes(cp.Rot[0], cp.Rot[1], cp.Rot[2]);
            double half = cp.Length / 2;
            var pts = new List<V3>();
            foreach (var end in new[] { -half, half })
                for (int i = 0; i < sides; i++)
                {
                    double a = 2 * Math.PI * i / sides;
                    pts.Add(cp.Center + ay * end + ax * (Math.Cos(a) * cp.Radius) + az * (Math.Sin(a) * cp.Radius));
                }
            var faces = new List<(int, int, int, int)>();
            for (int i = 0; i < sides; i++) faces.Add((i, (i + 1) % sides, sides + (i + 1) % sides, sides + i));
            AddHull(s, pts, faces, cp.Center);
            // pointed ends inside the hemispheres, so a tilted capsule is not drawn wider than it is
            V3 tipLo = cp.Center + ay * -(half + cp.Radius), tipHi = cp.Center + ay * (half + cp.Radius);
            for (int i = 0; i < sides; i++)
            {
                int n = (i + 1) % sides;
                Tri(s, pts[i], pts[n], tipLo, cp.Center); Tri(s, pts[sides + i], pts[sides + n], tipHi, cp.Center);
            }
        }
        else if (sh.MeshPhysics is { } mp && sh.MeshTris is { } mt)
        {
            var ue = mp.Select(p => new V3(p.X * 100, p.Z * 100, p.Y * 100)).ToList();
            var ctr = new V3(ue.Average(v => v.X), ue.Average(v => v.Y), ue.Average(v => v.Z));
            for (int t = 0; t + 2 < mt.Count; t += 6) Tri(s, ue[(int)mt[t]], ue[(int)mt[t + 1]], ue[(int)mt[t + 2]], ctr);
        }
    }

    static V3 PhysToUe(Vector3 p) => new(p.X * 100, p.Z * 100, p.Y * 100);

    /// DR2 cone colliders on trees with the apex below the base are canopies (pohutukawa: ~2.8 m radius, 6.4 m tall,
    /// apex ~1.5 m above the ground); upright cones are trunk flares.
    static bool IsCanopy(ObjectColliders.Shape sh)
    {
        if (sh.MeshPhysics is not { Count: > 1 } mp) return false;
        float ringY = mp.Take(mp.Count - 1).Average(p => p.Y);
        return mp[^1].Y < ringY;
    }

    /// Part of an inverted cone below `topZ` (UE cm): apex up to the cut, capped. False if the apex is above the cut.
    /// clip: each ring point above the cut is pulled down the cone to it; ring points already below stay, so a tilted
    /// cone keeps its low side at full radius (metre-wide panels). apex: the whole cone is scaled toward its apex until
    /// every ring point is at or below the cut and within maxRadius of the apex in plan (tilted cones stay as narrow as
    /// upright ones); cones tilted past their
    /// half angle (a ring point not above the apex) are not drawn.
    static bool AddClippedCone(ProcMesh.Section s, ObjectColliders.Shape sh, double topZ, bool uniform = false, double maxRadius = double.MaxValue)
    {
        var ue = sh.MeshPhysics!.Select(PhysToUe).ToList();
        var apex = ue[^1];
        if (apex.Z >= topZ) return false;
        List<V3> ring;
        if (uniform)
        {
            var rim = ue.Take(ue.Count - 1).ToList();
            if (rim.Any(r => r.Z <= apex.Z + 1)) return false;
            double t = Math.Min(1, rim.Min(r => (topZ - apex.Z) / (r.Z - apex.Z)));
            double reach = rim.Max(r => Math.Sqrt((r.X - apex.X) * (r.X - apex.X) + (r.Y - apex.Y) * (r.Y - apex.Y)));
            if (reach * t > maxRadius) t = maxRadius / reach;
            ring = rim.Select(r => apex + (r - apex) * t).ToList();
        }
        else ring = ue.Take(ue.Count - 1).Select(r => r.Z <= topZ ? r : apex + (r - apex) * ((topZ - apex.Z) / (r.Z - apex.Z))).ToList();
        var ctr = apex * 0.25 + ring.Aggregate((a, b) => a + b) * (0.75 / ring.Count);
        for (int i = 0; i < ring.Count; i++)
        {
            var n = ring[(i + 1) % ring.Count];
            Tri(s, apex, ring[i], n, ctr);
            if (i > 0 && i + 1 < ring.Count) Tri(s, ring[0], ring[i], n, ctr);
        }
        return true;
    }

    /// UE-space bounds of the collider itself, from its definition rather than the drawn hull: box corners, capsule
    /// segment +- radius, cone vertices.
    static (Vector3 mn, Vector3 mx) ColliderBounds(ObjectColliders.Shape sh)
    {
        V3 mn, mx;
        if (sh.Box is { } b)
        {
            var (ax, ay, az) = ObjectColliders.RotationAxes(b.Rot[0], b.Rot[1], b.Rot[2]);
            var e = Abs(ax) * (b.X / 2) + Abs(ay) * (b.Y / 2) + Abs(az) * (b.Z / 2);
            (mn, mx) = (b.Center - e, b.Center + e);
        }
        else if (sh.Capsule is { } cp)
        {
            var (_, ay, _) = ObjectColliders.RotationAxes(cp.Rot[0], cp.Rot[1], cp.Rot[2]);
            var e = Abs(ay) * (cp.Length / 2) + new V3(cp.Radius, cp.Radius, cp.Radius);
            (mn, mx) = (cp.Center - e, cp.Center + e);
        }
        else
        {
            var ue = sh.MeshPhysics!.Select(PhysToUe).ToList();
            mn = new V3(ue.Min(v => v.X), ue.Min(v => v.Y), ue.Min(v => v.Z));
            mx = new V3(ue.Max(v => v.X), ue.Max(v => v.Y), ue.Max(v => v.Z));
        }
        return (new Vector3((float)mn.X, (float)mn.Y, (float)mn.Z), new Vector3((float)mx.X, (float)mx.Y, (float)mx.Z));
        static V3 Abs(V3 v) => new(Math.Abs(v.X), Math.Abs(v.Y), Math.Abs(v.Z));
    }

    static void AddHull(ProcMesh.Section s, List<V3> p, List<(int a, int b, int c, int d)> quads, V3 centre)
    {
        foreach (var (a, b, c, d) in quads) { Tri(s, p[a], p[b], p[c], centre); Tri(s, p[a], p[c], p[d], centre); }
    }

    /// Triangle facing away from `inside` (UE front face: cross(b - a, c - a) points against the normal).
    static void Tri(ProcMesh.Section s, V3 a, V3 b, V3 c, V3 inside)
    {
        Vector3 A = new((float)a.X, (float)a.Y, (float)a.Z), B = new((float)b.X, (float)b.Y, (float)b.Z), C = new((float)c.X, (float)c.Y, (float)c.Z);
        var cr = Vector3.Cross(B - A, C - A);
        var outward = (A + B + C) / 3 - new Vector3((float)inside.X, (float)inside.Y, (float)inside.Z);
        if (Vector3.Dot(cr, outward) > 0) { (B, C) = (C, B); cr = -cr; }
        var n = cr.LengthSquared() > 0 ? Vector3.Normalize(-cr) : Vector3.UnitZ;
        int i0 = s.Pos.Count;
        foreach (var v in new[] { A, B, C }) { s.Pos.Add(v); s.Nrm.Add(n); s.Uv.Add(Vector2.Zero); }
        s.Idx.AddRange([(uint)i0, (uint)i0 + 1, (uint)i0 + 2]);
    }

    /// Render mesh placed by the instance transform. glTF front faces are CCW (outward cross product); the DR2 -> UE map
    /// mirrors, so each triangle's order is fixed against its outward normal mapped into UE.
    static void AddMesh(ProcMesh.Section s, Mesh mesh, Matrix4x4 m, StageBuild.Placement pl, Func<Vector3, V3> ue)
    {
        int b = s.Pos.Count;
        var w = new Vector3[mesh.Pos.Length];
        for (int i = 0; i < mesh.Pos.Length; i++)
        {
            w[i] = Vector3.Transform(mesh.Pos[i], m);
            var u = ue(w[i]);
            s.Pos.Add(new Vector3((float)u.X, (float)u.Y, (float)u.Z)); s.Nrm.Add(Vector3.Zero); s.Uv.Add(Vector2.Zero);
        }
        for (int t = 0; t + 2 < mesh.Idx.Length; t += 3)
        {
            uint i0 = mesh.Idx[t], i1 = mesh.Idx[t + 1], i2 = mesh.Idx[t + 2];
            var outDr2 = Vector3.Cross(w[i1] - w[i0], w[i2] - w[i0]);
            if (outDr2.LengthSquared() == 0) continue;
            var o0 = ue(w[i0]); var o1 = ue(w[i0] + Vector3.Normalize(outDr2));
            var outUe = new Vector3((float)(o1.X - o0.X), (float)(o1.Y - o0.Y), (float)(o1.Z - o0.Z));
            int a = b + (int)i0, bb = b + (int)i1, c = b + (int)i2;
            var cr = Vector3.Cross(s.Pos[bb] - s.Pos[a], s.Pos[c] - s.Pos[a]);
            if (Vector3.Dot(cr, outUe) > 0) (bb, c) = (c, bb);
            s.Nrm[a] += outUe; s.Nrm[bb] += outUe; s.Nrm[c] += outUe;
            s.Idx.AddRange([(uint)a, (uint)bb, (uint)c]);
        }
    }

    /// AddMesh with each triangle routed to target(t); vertices are duplicated per target section and carry the glb UV.
    /// Returns the number of triangles that went to a section where dr2(t) holds.
    /// fork extension: a mesh with its own vertex data (mesh.Own) keeps its normals, tangents (and binormal sign), UV1..UV3
    /// and colours instead of normals summed from the faces; a section that holds both kinds pads the others' entries.
    static int AddMeshSplit(Func<int, ProcMesh.Section> target, Func<int, bool> dr2, Mesh mesh, Matrix4x4 m, Func<Vector3, V3> ue)
    {
        var w = new Vector3[mesh.Pos.Length];
        var u = new Vector3[mesh.Pos.Length];
        for (int i = 0; i < mesh.Pos.Length; i++) { w[i] = Vector3.Transform(mesh.Pos[i], m); var q = ue(w[i]); u[i] = new((float)q.X, (float)q.Y, (float)q.Z); }
        var own = mesh.Own;
        Vector3[]? nUe = null, tUe = null; bool mirror = false;
        if (own is not null)
        {
            var o = ue(Vector3.Zero);
            Vector3 Dir(Vector3 v) { var q = ue(v) - o; var r = new Vector3((float)q.X, (float)q.Y, (float)q.Z); return r.LengthSquared() > 0 ? Vector3.Normalize(r) : r; }
            Matrix4x4.Invert(m, out var inv);
            var nm = Matrix4x4.Transpose(inv);
            nUe = own.Nrm.Select(n => Dir(Vector3.TransformNormal(n, nm))).ToArray();
            tUe = own.Tan.Select(t => Dir(Vector3.TransformNormal(t, m))).ToArray();
            mirror = m.GetDeterminant() < 0;   // the frame swaps (UE -> IR -> UE) cancel; an instance mirror flips the binormal
        }
        var maps = new Dictionary<ProcMesh.Section, Dictionary<uint, int>>();
        int n = 0;
        for (int t = 0; t + 2 < mesh.Idx.Length; t += 3)
        {
            uint i0 = mesh.Idx[t], i1 = mesh.Idx[t + 1], i2 = mesh.Idx[t + 2];
            var outDr2 = Vector3.Cross(w[i1] - w[i0], w[i2] - w[i0]);
            if (outDr2.LengthSquared() == 0) continue;
            var s = target(t / 3);
            if (!maps.TryGetValue(s, out var map)) maps[s] = map = new();
            int V(uint i)
            {
                if (map.TryGetValue(i, out var k)) return k;
                s.Pos.Add(u[i]); s.Nrm.Add(nUe?[i] ?? Vector3.Zero); s.Uv.Add(mesh.Uv[i]);
                if (own is not null)   // fork extension
                    AddOwn(s, tUe![i], own.TanSign[i] * (mirror ? -1 : 1) < 0, own.UvExtra[0][i], own.UvExtra[1][i], own.UvExtra[2][i], own.Colour?[i] ?? s.Color);
                else if (s.Colors.Count > 0) AddOwn(s, Vector3.Zero, false, Vector2.Zero, Vector2.Zero, Vector2.Zero, s.Color);
                return map[i] = s.Pos.Count - 1;
            }
            var o0 = ue(w[i0]); var o1 = ue(w[i0] + Vector3.Normalize(outDr2));
            var outUe = new Vector3((float)(o1.X - o0.X), (float)(o1.Y - o0.Y), (float)(o1.Z - o0.Z));
            int a = V(i0), bb = V(i1), c = V(i2);
            var cr = Vector3.Cross(s.Pos[bb] - s.Pos[a], s.Pos[c] - s.Pos[a]);
            if (Vector3.Dot(cr, outUe) > 0) (bb, c) = (c, bb);
            if (own is null) { s.Nrm[a] += outUe; s.Nrm[bb] += outUe; s.Nrm[c] += outUe; }   // fork extension: own normals kept
            s.Idx.AddRange([(uint)a, (uint)bb, (uint)c]);
            if (dr2(t / 3)) n++;
        }
        return n;
    }

    /// fork extension: the per-vertex data of the vertex just added (index Pos.Count - 1), after padding the lists for the
    /// earlier vertices of the section that had none (zero tangent = derived from the normal, the section colour).
    static void AddOwn(ProcMesh.Section s, Vector3 tan, bool flip, Vector2 uv1, Vector2 uv2, Vector2 uv3, uint colour)
    {
        int n = s.Pos.Count - 1;
        while (s.Tan.Count < n) s.Tan.Add(Vector3.Zero);
        while (s.TanFlip.Count < n) s.TanFlip.Add(false);
        while (s.Uv1.Count < n) s.Uv1.Add(Vector2.Zero);
        while (s.Uv2.Count < n) s.Uv2.Add(Vector2.Zero);
        while (s.Uv3.Count < n) s.Uv3.Add(Vector2.Zero);
        while (s.Colors.Count < n) s.Colors.Add(s.Color);
        s.Tan.Add(tan); s.TanFlip.Add(flip); s.Uv1.Add(uv1); s.Uv2.Add(uv2); s.Uv3.Add(uv3); s.Colors.Add(colour);
    }

    /// UE-space axis-aligned box of a local box under the instance transform.
    static (V3 mn, V3 mx) WorldBox(Vector3 lmn, Vector3 lmx, Matrix4x4 m, Func<Vector3, V3> ue)
    {
        var mn = new V3(double.MaxValue, double.MaxValue, double.MaxValue); var mx = new V3(double.MinValue, double.MinValue, double.MinValue);
        foreach (var x in new[] { lmn.X, lmx.X }) foreach (var y in new[] { lmn.Y, lmx.Y }) foreach (var z in new[] { lmn.Z, lmx.Z })
        {
            var u = ue(Vector3.Transform(new Vector3(x, y, z), m));
            mn = new V3(Math.Min(mn.X, u.X), Math.Min(mn.Y, u.Y), Math.Min(mn.Z, u.Z));
            mx = new V3(Math.Max(mx.X, u.X), Math.Max(mx.Y, u.Y), Math.Max(mx.Z, u.Z));
        }
        return (mn, mx);
    }

    /// Crowns mode: a small octahedron high in the tree, centred over the render bounds; radius at most a fraction of the
    /// smaller plan extent of the scaled DR2 bounds, shrunk to keep crown_road_margin_m from the road edges (null:
    /// dropped). DR2 local Y is up.
    static (V3 mn, V3 mx)? Crown(Mesh mesh, Matrix4x4 m, Func<Vector3, V3> ue, RoadCorridor road, Toml cfg)
    {
        var (wmn, wmx) = WorldBox(mesh.Min, mesh.Max, m, ue);
        double sx = Vector3.TransformNormal(Vector3.UnitX, m).Length(), sz = Vector3.TransformNormal(Vector3.UnitZ, m).Length();
        double plan = Math.Min((mesh.Max.X - mesh.Min.X) * sx, (mesh.Max.Z - mesh.Min.Z) * sz) * 100;
        double r = Math.Min(cfg.Num("objects", "crown_max_radius_m") * 100, cfg.Num("objects", "crown_radius_factor") * plan / 2);
        double bottom = wmn.Z + (wmx.Z - wmn.Z) * cfg.Num("objects", "crown_bottom_fraction");
        if (bottom - wmn.Z < cfg.Num("objects", "crown_min_bottom_m") * 100) return null;
        var c = ue(Vector3.Transform((mesh.Min + mesh.Max) / 2, m));
        double clearance = road.QueryNear(c.X, c.Y).clearance - cfg.Num("objects", "crown_road_margin_m") * 100;
        r = Math.Min(r, clearance);
        if (r < cfg.Num("objects", "crown_min_radius_m") * 100) return null;
        return (new V3(c.X - r, c.Y - r, bottom), new V3(c.X + r, c.Y + r, wmx.Z));
    }

    /// Deepest reach of a placed render mesh into the road corridor (over road surface, car_height_min_m .. overhang).
    static double MeshDepth(Mesh mesh, Matrix4x4 m, Func<Vector3, V3> ue, RoadProbe probe, double overhang)
    {
        var (bmn, bmx) = WorldBox(mesh.Min, mesh.Max, m, ue);
        var bc = (bmn + bmx) * 0.5;
        if (probe.Road.QueryNear(bc.X, bc.Y).clearance > Math.Sqrt(Math.Pow(bmx.X - bmn.X, 2) + Math.Pow(bmx.Y - bmn.Y, 2)) / 2) return 0;
        var w = mesh.Pos.Select(p => ue(Vector3.Transform(p, m))).ToArray();
        double best = 0;
        for (int t = 0; t + 2 < mesh.Idx.Length; t += 3)
            best = Math.Max(best, probe.TriangleDepth(w[mesh.Idx[t]], w[mesh.Idx[t + 1]], w[mesh.Idx[t + 2]], 50, probe.HMin, overhang));
        return best;
    }

    static void AddOctahedron(ProcMesh.Section s, (V3 mn, V3 mx) box)
    {
        var (mn, mx) = box;
        var c = (mn + mx) * 0.5;
        var top = new V3(c.X, c.Y, mx.Z); var bot = new V3(c.X, c.Y, mn.Z);
        V3[] ring = [new(mn.X, c.Y, c.Z), new(c.X, mn.Y, c.Z), new(mx.X, c.Y, c.Z), new(c.X, mx.Y, c.Z)];
        for (int i = 0; i < 4; i++) { Tri(s, ring[i], ring[(i + 1) % 4], top, c); Tri(s, ring[i], ring[(i + 1) % 4], bot, c); }
    }
}
