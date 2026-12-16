using System.Numerics;
using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension (IR stages): the ground in the game's own tiling textures (NativeGround.cs) instead of the ground
/// bake's aerial imagery: the sections Visuals.Build draws the terrain with, and their check.
internal static partial class Visuals
{
    /// Whether the build writes its own textures / MICs (Dr2Materials): DR2 textures, the ground bake, or the native ground.
    internal static bool MicWriter(Options opt) => opt.Dr2 || opt.GroundBake is not null || opt.NativeGround is not null;

    /// The terrain (collision ground drawn as terrain, triangles over no road) and the ground looks' sections in native
    /// textures: returns section 1 (the first part) and its material; the other parts go to extra, named
    /// terrain:native_<class>_<variant> or terrain:lining_<name> (the [textured] ground looks, as with the ground bake).
    static (ProcMesh.Section terrain, int mat) NativeGroundSections(Options opt, Toml cfg,
        SortedDictionary<(string cls, int variant), ProcMesh.Section> parts, Dictionary<string, GroundLooks.Lining> looks, Dr2Materials? dr2, Func<string, string, int> matPath,
        List<(string name, ProcMesh.Section s, int mat)> extra, JsonObject r,
        Func<CUE4Parse.FileProvider.DefaultFileProvider>? openGame = null,   // openGame: the relief's maps
        GroundBlend? blend = null)   // Visuals.NativeGroundBlend.cs; null: off
    {
        if (!opt.Textured || opt.Dr2) throw new ArgumentException("--visuals-native-ground needs --visuals-textured 1 without --visuals-dr2 (IR stages)");
        if (opt.Ground != "collision") throw new ArgumentException("--visuals-native-ground draws the collision ground (--visuals-ground collision)");
        if (dr2 is null) throw new ArgumentException("--visuals-native-ground needs the MIC writer");
        var ng = NativeGround.Load(opt.NativeGround!);
        var used = GroundLooks.Used(looks);   // normals normalised
        var secs = new List<(string name, ProcMesh.Section s, int mat)>();
        var rep = new JsonObject { ["config"] = ng.Path, ["default"] = ng.Default, ["tile_scale"] = ng.TileScale, ["seed"] = ng.Seed, ["patch_m"] = ng.PatchM };
        var relief = NativeRelief.Find(ng, parts.Keys.Select(k => k.cls).Concat(blend?.Classes ?? []), used.Where(l => !l.Name.StartsWith(NativeGround.LiningPrefix)), dr2, openGame, rep);   // Visuals.NativeGroundRelief.cs
        var list = new JsonArray();
        foreach (var ((cls, v), s) in parts.Where(p => p.Value.Idx.Count > 0))   // none left: all of it in the road's edge (RoadEdges)
        {
            var c = ng.Classes[cls];
            double tile = ng.Repeat(c);
            var uv = BoxUv(s, (float)(tile * 100));
            string look = c.Look(v);
            int mat = c.Material is not null ? matPath(c.Material, "MaterialInstanceConstant") : matPath(relief.Mic($"native_{cls}_{v}", look, s), "MaterialInstanceConstant");
            string name = $"{NativeGround.SectionPrefix}{cls}_{v}";
            secs.Add((name, s, mat));
            list.Add(new JsonObject { ["name"] = name, ["class"] = cls, ["look"] = look, ["tile_m"] = tile, ["triangles"] = s.Idx.Count / 3, ["uv"] = uv,
                                      ["relief"] = c.Material is null && relief.On(look) });
        }
        foreach (var l in used.Where(l => !l.Name.StartsWith(NativeGround.LiningPrefix)))   // [textured] ground looks, as with the bake
        {
            string name = GroundLooks.SectionPrefix + l.Name;
            var uv = BoxUv(l.Section, (float)(l.TileM * 100));
            secs.Add((name, l.Section, matPath(relief.Mic("lining_" + l.Name, l.Texture, l.Section), "MaterialInstanceConstant")));
            list.Add(new JsonObject { ["name"] = name, ["class"] = "lining_" + l.Name, ["look"] = l.Texture, ["tile_m"] = l.TileM, ["triangles"] = l.Section.Idx.Count / 3, ["uv"] = uv,
                                      ["relief"] = relief.On(l.Texture) });
        }
        blend?.AddSections(dr2, relief, matPath, secs, list, rep);
        if (secs.Count == 0) throw new InvalidDataException("--visuals-native-ground: no terrain triangles to draw");
        rep["terrain"] = secs[0].name;   // drawn as section 1 ("terrain")
        rep["sections"] = list;
        var counts = new JsonObject();
        foreach (var g in parts.GroupBy(p => p.Key.cls)) counts[g.Key] = g.Sum(p => p.Value.Idx.Count / 3);
        rep["triangles_by_class"] = counts;
        r["native_ground"] = rep;
        Console.WriteLine($"visuals: native ground: {string.Join(", ", counts.Select(x => $"{x.Key} {x.Value}"))} triangles in {secs.Count} sections " +
                          $"(tile scale {ng.TileScale}, seed {ng.Seed}); no aerial imagery; relief: {rep["relief"]!["summary"]}" +
                          (rep["blend"] is { } b ? $"; blend: {b["summary"]}" : ""));
        extra.AddRange(secs.Skip(1));
        return (secs[0].s, secs[0].mat);
    }

    /// The ground in the native ground's classes and variants: the terrain by slope, the classes' own codes as they are.
    static SortedDictionary<(string cls, int variant), ProcMesh.Section> NativeParts(Options opt, ProcMesh.Section terrain,
        Dictionary<string, GroundLooks.Lining> looks)
    {
        var ng = NativeGround.Load(opt.NativeGround!);
        var parts = NativeGround.Classify(ng, terrain);
        foreach (var l in GroundLooks.Used(looks).Where(l => l.Name.StartsWith(NativeGround.LiningPrefix)))
            foreach (var (k, s) in NativeGround.ByVariant(ng, ng.Classes[l.Name[NativeGround.LiningPrefix.Length..]], l.Section))
            {
                if (!parts.TryGetValue(k, out var into)) { parts[k] = s; continue; }
                Append(into, s);
            }
        return parts;
    }

    static void Append(ProcMesh.Section into, ProcMesh.Section s)
    {
        uint o = (uint)into.Pos.Count;
        into.Pos.AddRange(s.Pos); into.Nrm.AddRange(s.Nrm); into.Uv.AddRange(s.Uv);
        into.Idx.AddRange(s.Idx.Select(i => i + o));
    }

    /// The native ground's sections (from the build report) in the built cell: each there, no aerial imagery tiles
    /// anywhere, and every triangle's UVs at least 1/sqrt 3 of its true area at the section's repeat (box projection:
    /// none stretched, also on steep faces).
    static int CheckNativeGround(LegacyPackage cell, TextWriter w, JsonNode? visualsReport)
    {
        if (visualsReport?["native_ground"] is not JsonObject ng) return 0;
        int failures = 0;
        void C(bool ok, string what) { w.WriteLine($"{Advisory.Verdict(ok, what, out var bad)} {what}"); if (bad) failures++; }
        var pmcs = Enumerable.Range(0, cell.ExportCount).Where(i => cell.ExportClass(i) == "ProceduralMeshComponent").ToList();
        int e = pmcs.MaxBy(i => cell.GetExportData(i).Length);
        var c = ProcMesh.Parse(cell.GetExportData(e), e);
        int p = c.Slots[3].at; int n = BitConverter.ToInt32(c.Data, p); p += 4;
        var secs = new List<ProcMesh.Section>();
        for (int i = 0; i < n; i++) secs.Add(ProcMesh.ReadSection(c.Data, ref p, out _));
        var names = (visualsReport["sections"] as JsonArray)?.Select(x => x!.GetValue<string>()).ToList() ?? [];
        string first = ng["terrain"]!.GetValue<string>();
        var listed = (ng["sections"] as JsonArray ?? []).OfType<JsonObject>().ToList();
        int missing = 0, nTri = 0, stretched = 0; double minRatio = double.MaxValue;
        var relief = new ReliefTally();   // Visuals.NativeGroundRelief.cs
        foreach (var s in listed)
        {
            string name = s["name"]!.GetValue<string>();
            int idx = name == first ? 1 : names.IndexOf(name);
            if (idx < 1 || idx >= secs.Count) { missing++; continue; }
            var tr = secs[idx];
            relief.Add(s, tr);
            double rep = s["tile_m"]!.GetValue<double>() * 100;
            for (int t = 0; t + 2 < tr.Idx.Count; t += 3)
            {
                var (a, b, d) = ((int)tr.Idx[t], (int)tr.Idx[t + 1], (int)tr.Idx[t + 2]);
                double area = Vector3.Cross(tr.Pos[b] - tr.Pos[a], tr.Pos[d] - tr.Pos[a]).Length();
                if (area < 1) continue;
                var du = tr.Uv[b] - tr.Uv[a]; var dv = tr.Uv[d] - tr.Uv[a];
                double ratio = Math.Abs(du.X * dv.Y - du.Y * dv.X) * rep * rep / area;
                nTri++; minRatio = Math.Min(minRatio, ratio); if (ratio < 0.57) stretched++;
            }
        }
        C(missing == 0 && listed.Count > 0, $"visuals: native ground: {listed.Count} sections in the cell ({missing} missing), section 1 = {first}");
        C(visualsReport["ground_bake"] is null && !names.Any(x => x.StartsWith("terrain:") && !x.StartsWith(NativeGround.SectionPrefix)
                                                               && !x.StartsWith(GroundLooks.SectionPrefix)),
          "visuals: native ground: no aerial imagery tile sections");
        C(stretched == 0 && nTri > 0, $"visuals: native ground box UVs: UV / true area at least {(nTri > 0 ? minRatio : 0):0.000} on all {nTri} triangles " +
                                      $"(1/sqrt 3 = 0.577; {stretched} stretched)");
        relief.Check(C);
        return failures;
    }
}
