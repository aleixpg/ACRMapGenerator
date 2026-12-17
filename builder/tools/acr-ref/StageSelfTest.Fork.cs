using System.Numerics;

namespace AcrRef;

/// fork extension: stage-selftest's checks of the fork's own code, called from Run.
internal static partial class StageSelfTest
{
    /// The export's size counted before it is written (Visuals: the cell's 2 GiB; decor budget in bytes).
    static void SectionBytesTest(Action<bool, string> check)
    {
        var sectionBytes = ProcMesh.CheckSectionBytes();
        check(sectionBytes.Length == 0, "ProcMesh.SectionBytes = the bytes WriteSection writes" + (sectionBytes.Length > 0 ? $": {sectionBytes}" : ""));
    }

    /// The ground laid under what the car knocks over: under a bridge the road below for what stands there, the bridge's
    /// for what stands on it, and none where there is no ground (GameMeshInstances.KnockOver.cs).
    static void KnockGroundTest(Action<bool, string> check)
    {
        var problem = GameMeshInstances.SelfTestTiles();
        check(problem is null, "ground under what the car knocks over: on the road its prop stands on, over or under a bridge" + (problem is null ? "" : $": {problem}"));
    }

    /// The ground levelled for the service park (ServicePark.FlattenGround): where two of its sections meet, on the slope
    /// round the pad too, both have the same normal, so the light does not break between their textures.
    static void PadLightTest(Action<bool, string> check)
    {
        static Vector3 Point(int i, int j) => new(i * 200, j * 200, 500 * MathF.Sin(i * 0.2f) * MathF.Cos(j * 0.17f));
        var parts = new[] { new ProcMesh.Section(), new ProcMesh.Section() };   // in turns, 5 cells wide
        var ids = new Dictionary<(int, int, int), uint>();
        const int N = 60;
        for (int j = 0; j < N; j++)
            for (int i = 0; i < N; i++)
            {
                int of = i / 5 % 2; var s = parts[of];
                uint At(int x, int y)
                {
                    if (ids.TryGetValue((of, x, y), out var v)) return v;
                    s.Pos.Add(Point(x, y)); s.Nrm.Add(Vector3.UnitZ); s.Uv.Add(Vector2.Zero);
                    return ids[(of, x, y)] = (uint)s.Pos.Count - 1;
                }
                s.Idx.AddRange([At(i, j), At(i, j + 1), At(i + 1, j), At(i + 1, j), At(i, j + 1), At(i + 1, j + 1)]);
            }
        var rep = ServicePark.FlattenGround(new ServicePark.Pad(0, 60, 60, 8, -15, 15, -15, 15), parts, new System.Text.Json.Nodes.JsonArray("terrain:a", "terrain:b"));
        var other = new Dictionary<Vector3, Vector3>();
        for (int i = 0; i < parts[0].Pos.Count; i++) other[parts[0].Pos[i]] = parts[0].Nrm[i];
        int shared = 0, broken = 0;
        for (int i = 0; i < parts[1].Pos.Count; i++)
            if (other.TryGetValue(parts[1].Pos[i], out var n)) { shared++; if (Vector3.Distance(n, parts[1].Nrm[i]) > 1e-4f) broken++; }
        check(rep.Count == 2 && shared > 0 && broken == 0, $"service park pad: {broken} of {shared} points shared by two ground sections with a normal of their own in each");
    }

    /// The native ground's blend (NativeGround.Blend.cs): a bumpy slope of 4 x 1 m cells with a rock edge across it, and a
    /// strip beside it that is not ground (a verge). Split, the two still meet side to side (no cracks), keep their area
    /// and have no side in the band with its ends more than a step apart that is long enough to split; and BC5 keeps a
    /// normal map's values.
    static void GroundBlendTest(Action<bool, string> check)
    {
        static Vector3 Point(int i, int j) => new(i * 100, j * 400, 60 * ((i * 7 + j * 3) % 5));
        static float Area(IReadOnlyList<Vector3> p, IEnumerable<(int a, int b, int c)> tri) => tri.Sum(t => Vector3.Cross(p[t.b] - p[t.a], p[t.c] - p[t.a]).Length() / 2);
        const int W = 40, H = 12;
        var m = new NativeGround.Mesh();
        for (int j = 0; j <= H; j++)
            for (int i = 0; i <= W; i++)
            {
                m.At[NativeGround.Key(Point(i, j))] = m.Pos.Count;
                m.Pos.Add(Point(i, j)); m.Nrm.Add(Vector3.UnitZ); m.Look.Add(0); m.Dirt.Add(-1); m.Metres.Add(j);
                m.Rock.Add((i - 12 + 5 * MathF.Sin(j)) / 4);
            }
        for (int j = 0; j < H; j++)
            for (int i = 0; i < W; i++)
            {
                int a = j * (W + 1) + i, b = a + 1, c = a + W + 1, d = c + 1;
                m.Tri.Add((a, c, b, -1)); m.Tri.Add((b, c, d, -1));
            }
        var strip = new ProcMesh.Section();
        for (int i = 0; i <= W; i++)
            foreach (var p in new[] { Point(i, 0), Point(i, 0) - new Vector3(0, 100, 0) }) { strip.Pos.Add(p); strip.Nrm.Add(Vector3.UnitZ); strip.Uv.Add(new Vector2(p.X, p.Y)); }
        for (uint i = 0; i < W; i++) strip.Idx.AddRange([2 * i, 2 * i + 2, 2 * i + 1, 2 * i + 1, 2 * i + 2, 2 * i + 3]);
        IEnumerable<(int, int, int)> Strip() => Enumerable.Range(0, strip.Idx.Count / 3).Select(t => ((int)strip.Idx[3 * t], (int)strip.Idx[3 * t + 1], (int)strip.Idx[3 * t + 2]));
        IEnumerable<(int, int, int)> Ground() => m.Tri.Select(t => (t.a, t.b, t.c));
        float before = Area(m.Pos, Ground()) + Area(strip.Pos, Strip());
        // each side of a triangle, by its ends' places, is another's the other way round, but those at the outline
        int Open()
        {
            var sides = new Dictionary<(Vector3, Vector3), int>();
            void Add(Vector3 a, Vector3 b) { if (sides.TryGetValue((b, a), out var n) && n > 0) sides[(b, a)] = n - 1; else sides[(a, b)] = sides.GetValueOrDefault((a, b)) + 1; }
            foreach (var (a, b, c) in Ground()) { Add(m.Pos[a], m.Pos[b]); Add(m.Pos[b], m.Pos[c]); Add(m.Pos[c], m.Pos[a]); }
            foreach (var (a, b, c) in Strip()) { Add(strip.Pos[a], strip.Pos[b]); Add(strip.Pos[b], strip.Pos[c]); Add(strip.Pos[c], strip.Pos[a]); }
            return sides.Where(x => x.Value > 0).Count(x => !Outline(x.Key.Item1, x.Key.Item2));
        }
        static bool Outline(Vector3 a, Vector3 b) => a.X == b.X && a.X is 0 or W * 100 && b.X == a.X || a.Y == b.Y && (a.Y == H * 400 || a.Y == -100);
        int cracksBefore = Open();
        int added = NativeGround.Refine(m, 50, 100, 100000), along = NativeGround.Follow(m, strip);
        int cracks = Open();
        float after = Area(m.Pos, Ground()) + Area(strip.Pos, Strip());
        bool smooth = m.Tri.All(t => new[] { (t.a, t.b), (t.b, t.c), (t.c, t.a) }.All(e => !NativeGround.Splits(m, e.Item1, e.Item2, 50, 100)));
        bool uv = strip.Uv.Count == strip.Pos.Count && strip.Pos.Zip(strip.Uv).All(x => Vector2.Distance(new(x.First.X, x.First.Y), x.Second) < 0.1f);
        check(cracksBefore == 0 && cracks == 0 && added > 100 && along > 0 && smooth && uv && MathF.Abs(after - before) < before * 1e-4f,
              $"native ground blend: {added} triangles added to a rock edge and {along} to the verge beside it, {cracks} open sides, area {after / before:F5} of before, bands in steps: {smooth}, the verge's UVs kept: {uv}");
        check(NativeGround.Refine(m, 5, 100, 10) == -1, "native ground blend: past its limit of triangles it says so");

        // after the classes are parted along smooth lines (NativeGround.Borders.cs): the shares go through those cuts, and no cracks
        NativeGround.Class Cls(string name, double? slope) => new(name, ["/Game/T"], null, 4, slope, []);
        var cfg = new NativeGround.Config("", "grass", 1, 1, 20, new[] { Cls("grass", null), Cls("dirt", 15), Cls("rock", 25) }.ToDictionary(c => c.Name));
        var hill = new ProcMesh.Section();
        for (int j = 0; j <= H; j++)
            for (int i = 0; i <= W; i++) { hill.Pos.Add(new(i * 100, j * 100, 300 * MathF.Sin(i * 0.35f) + 4 * ((i * 7 + j * 3) % 5))); hill.Nrm.Add(Vector3.Zero); hill.Uv.Add(Vector2.Zero); }
        for (int j = 0; j < H; j++)
            for (int i = 0; i < W; i++)
            {
                uint a = (uint)(j * (W + 1) + i), b = a + 1, c = a + W + 1, d = c + 1;
                hill.Idx.AddRange([a, c, b, b, c, d]);
            }
        NativeGround.Weld([hill]);
        NativeGround.Bands(cfg, [hill], []);
        var parts = NativeGround.ClassifySmooth(cfg, hill, new(2, 0)).Values.ToList();
        var whole = NativeGround.Weld(parts, [], _ => 0, 100);
        int Sides()
        {
            var sides = new HashSet<(int, int)>();
            foreach (var (a, b, c, _) in whole.Tri) foreach (var (u, v) in new[] { (a, b), (b, c), (c, a) }) if (!sides.Remove((v, u))) sides.Add((u, v));
            return sides.Count(e => !(whole.Pos[e.Item1].X == whole.Pos[e.Item2].X && whole.Pos[e.Item1].X is 0 or W * 100 || whole.Pos[e.Item1].Y == whole.Pos[e.Item2].Y && whole.Pos[e.Item1].Y is 0 or H * 100));
        }
        float own = Area(hill.Pos, Enumerable.Range(0, hill.Idx.Count / 3).Select(t => ((int)hill.Idx[3 * t], (int)hill.Idx[3 * t + 1], (int)hill.Idx[3 * t + 2])));
        int cut = whole.Tri.Count - hill.Idx.Count / 3, open = Sides(), more = NativeGround.Refine(whole, 50, 100, 100000);
        float all = Area(whole.Pos, whole.Tri.Select(t => (t.a, t.b, t.c)));
        check(parts.Count == 3 && cut > 0 && open == 0 && more > 0 && Sides() == 0 && MathF.Abs(all - own) < own * 1e-4f && whole.Dirt.Min() < 0 && whole.Dirt.Max() > 1,
              $"native ground blend: {parts.Count} classes parted along smooth lines ({cut} triangles more) and blended ({more} more), {Sides()} open sides, area {all / own:F5} of before");

        var px = new byte[16 * 16 * 4];
        for (int i = 0; i < 256; i++) (px[i * 4], px[i * 4 + 1]) = ((byte)(i % 16 * 9 + 40), (byte)(i / 16 * 5 + 100));
        var back = Dds.DecodeBlocks(Dds.Fmt.BC5, Dds.EncodeBc5(px, 16, 16), 16, 16);
        int off = Enumerable.Range(0, 256).Max(i => Math.Max(Math.Abs(back[i * 4] - px[i * 4]), Math.Abs(back[i * 4 + 1] - px[i * 4 + 1])));
        var chain = Dds.Chain(Dds.Fmt.BC5, px, 16, 16);
        check(off <= 3 && chain.Select(x => x.Length).SequenceEqual([256, 64, 16, 16, 16]), $"BC5 of a normal map: at most {off} of 255 off, mips {string.Join(", ", chain.Select(x => x.Length))} bytes");
    }

    /// Another region's dust and tyre marks put into the host's level (WheelEffects.cs); without the level (a root of the four
    /// packages above only) nothing to do.
    static void WheelEffectsTest(string root, string usmap, Action<bool, string> check)
    {
        var level = Path.Combine(root, Scenery.Persistent + ".umap");
        if (!File.Exists(level)) return;
        var problem = WheelEffects.SelfTest(level, usmap);
        check(problem is null, "wheel effects: Greece's set put into the host's level reads back, every other export as it was" + (problem is null ? "" : $": {problem}"));
    }

    /// GameMeshInstances: appending exports to the host cell. One export (a copy of the SplinesActor's
    /// Root, under a new name, with a new import) is appended and made a dependency of the actor; the saved package
    /// reloads with every original export's entry fields and data unchanged, the new export and both dependency lists
    /// read back, and saving the reloaded package reproduces it byte for byte. Cluster trees over random instances pass
    /// the stage-check tree checks.
    static void AppendTest(string root, Action<bool, string> check)
    {
        var path = HostPaths.Resolve(root, HostPaths.Cell);
        var pkg = new LegacyPackage(path);
        int n0 = pkg.ExportCount, i0 = pkg.ImportCount;
        int actor = Enumerable.Range(0, n0).Single(e => pkg.ExportClass(e) == "SplinesActor");
        int rootComp = Enumerable.Range(0, n0).Single(e => pkg.ExportOuter(e) == actor + 1 && pkg.ExportName(e) == "Root");
        var before = Enumerable.Range(0, n0).Select(e => (pkg.ExportName(e), pkg.ExportClass(e), pkg.ExportOuter(e), pkg.GetExportData(e), pkg.ExportDeps(e).Select(d => (d.kind, d.index)).ToList())).ToList();
        var actorDeps = pkg.ExportDeps(actor).Select(d => (d.kind, d.index)).ToList();
        int engine = pkg.FindImport("/Script/CoreUObject", "Package", 0, "/Script/Engine");
        int cls = pkg.FindOrAddImport("/Script/CoreUObject", "Class", engine, "AcrMgSelfTestClass");
        var data = pkg.GetExportData(rootComp);
        int added = pkg.AddExport(cls, 0, actor + 1, "AcrMgSelfTest", 2, 0, true, data);
        pkg.SetExportDeps(added - 1, [], [rootComp + 1], [cls], [actor + 1]);
        pkg.AddExportDep(actor, "CBS", added);
        var (h, u) = pkg.Save();
        var tmp = Path.Combine(Path.GetTempPath(), $"acrref-selftest-{Environment.ProcessId}");
        Directory.CreateDirectory(tmp);
        try
        {
            var file = Path.Combine(tmp, Path.GetFileName(path));
            File.WriteAllBytes(file, h);
            File.WriteAllBytes(Path.ChangeExtension(file, ".uexp"), u);
            var back = new LegacyPackage(file);
            bool same = Enumerable.Range(0, n0).All(e => back.ExportName(e) == before[e].Item1 && back.ExportClass(e) == before[e].Item2 && back.ExportOuter(e) == before[e].Item3
                && back.GetExportData(e).AsSpan().SequenceEqual(before[e].Item4)
                && (e == actor || back.ExportDeps(e).Select(d => (d.kind, d.index)).SequenceEqual(before[e].Item5)));
            var newDeps = back.ExportDeps(added - 1).Select(d => (d.kind, d.index)).ToList();
            bool appended = back.ExportCount == n0 + 1 && back.ImportCount == i0 + 1 && back.ExportName(added - 1) == "AcrMgSelfTest_1"
                && back.ExportClass(added - 1) == "AcrMgSelfTestClass" && back.ExportOuter(added - 1) == actor + 1 && back.GetExportData(added - 1).AsSpan().SequenceEqual(data)
                && newDeps.SequenceEqual([("CBS", rootComp + 1), ("SBC", cls), ("CBC", actor + 1)])
                && back.ExportDeps(actor).Select(d => (d.kind, d.index)).ToHashSet().SetEquals(actorDeps.Append(("CBS", added)));
            var (h2, u2) = back.Save();
            check(same && appended && h2.AsSpan().SequenceEqual(h) && u2.AsSpan().SequenceEqual(u),
                  $"LegacyPackage appended export: {Path.GetFileName(path)} {n0} -> {back.ExportCount} exports, original exports unchanged, the new one and the actor's dependency on it read back, re-save byte-identical");
        }
        finally { Directory.Delete(tmp, true); }
        var trees = new List<string>();
        bool ok = true;
        foreach (var (count, leaf) in new[] { (1, 1), (6, 1), (56, 1), (200, 79), (3000, 16), (5000, 1) })
        {
            var (problem, nodes) = GameMeshInstances.SelfTestTree(count, leaf, count);
            ok &= problem is null;
            trees.Add($"{count}/{leaf}: {nodes} nodes{(problem is null ? "" : $" ({problem})")}");
        }
        check(ok, $"cluster trees (instances/per leaf: nodes): {string.Join(", ", trees)}");
    }
}
