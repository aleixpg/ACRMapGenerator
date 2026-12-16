using System.Numerics;
using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension, IR stages: the road's edge drawn as the game's own stages draw it, worn from the road into the grass,
/// instead of one triangle's material ending and the next one's beginning on a straight line.
/// The game's road meshes have a strip of 2 m between the road and the terrain (SM_MonteCarloS2SisteronTrack0001_Road_0):
/// UV0 U runs 0 (road side) to 1 (outer side), V along the road; UV1.. and the vertex colour are the road's. The
/// "SideInner" materials there (IsTrim, UseTrimMasks) read a mask by that UV0: the first texture (the asphalt) ends at
/// about U 0.2 on an uneven line, and the second is there alone from about 0.4.
/// Here the triangles from road_edge_inset_m inside the road's edge to road_edge_width_m further out are taken from their
/// sections, cut along lines beside the edge, and drawn in sections of their own. Nothing is laid over the ground: it is the
/// same surface cut elsewhere. Two bands, each with the mask's uneven line in it (a look has either or both):
///   road_edge = "<material>": the game's own edge material, asphalt into loose stones, the line on the road's edge, so the
///     road keeps its width ("road:edge_<style>");
///   road_edge_ground = "<texture>": that texture (the stones, or a gravel road's own gravel; road_edge_ground_tint,
///     road_edge_ground_tile_m) into the ground beside it, the line road_edge_rim_m out from the edge (0: on it), in a copy of
///     the game's edge material with the two textures changed (Dr2Materials.EdgeMic; "road:verge_<style>_<ground>"). Only
///     with the native ground: each of its textures gets a strip of its own, worn into that same texture, so the strip
///     ends in what lies beside it. The strip is narrow: the material draws from above and would smear on a bank.
/// A gravel road is not worn into anything first: with road_edge_blend = true instead of the two, one band thins the road's own
/// material out into the ground beside it, in a copy of the game's gravel roadside made a child of that material
/// (Dr2Materials.EdgeRoadMic, the same "road:verge_<style>_<ground>"). That one blends by UV0 U and the gravels' height, all
/// road at U 0. The blend is the material's own and asks for the game's layout: U 0 to 1 over road_edge_mask_m (2 m on every
/// gravel stage, whatever the road's own repeat across), V the road's (road_uv0_along_m), and its region's road_edge_blend_mix.
/// road_edge_mask_m is the mask's size across: the larger, the wider the two textures are mixed.
/// Where a stage's road has such an edge, the codes of road_edge_open_codes (the verge, an earth ditch) are drawn as the
/// ground around them instead of as a band of their own (OpenGround): grass begins beside the stones.
/// Both lines wander along the road besides the mask's own unevenness (road_edge_wear_m, road_edge_wander_m).
/// The edge is where a road triangle (or a painted line's) meets ground, side roads' too. It gets no strip beside the linings of
/// road_edge_not_over (a concrete ditch), on the triangles where the road's look changes (RoadLooks' line), nor beside a look without
/// either key. Only how it is drawn: the car drives on each triangle's own surface code. Without the keys nothing changes.
internal sealed class RoadEdges
{
    /// How far (cm) from an edge a vertex's distance is looked for; further is all the same to the strip.
    const float Reach = 600;
    /// A vertex this near (cm) to a cut is on it: no slivers.
    const float Snap = 1;

    /// An edge segment from A to B, the ground beside it taking a strip or not; its place in its chain, how far along (cm).
    sealed class Seg { public Vector3 A, B; public bool Ground; public int Style = -1, Look = -1; public int Chain = -1, At; public float From; }

    readonly List<Seg> _segs = new();
    readonly List<List<int>> _chains = new();
    readonly Dictionary<(int, int), List<int>> _cells = new();
    HashSet<string> _not = [];

    /// A section of the ground and what it is drawn in (null: not a tiling texture known here).
    internal sealed record Ground(string Name, ProcMesh.Section Section, string? Texture, double TileM);
    /// Road: the road's own material instead of a texture, the ground's gain in it and how the two mix (ExternalBlendingParams).
    internal sealed record Stones(string Texture, double TileM, float[]? Tint, string? Road = null, double Gain = 1, float[]? Blend = null);
    /// The material of stones worn into a ground, by the strip's name; null: there is none.
    internal delegate string? Mic(string name, Stones stones, Ground ground);

    static string? Key(Toml cfg, string key) => cfg["textured"].TryGetValue(key, out var v) && v is string { Length: > 0 } s ? s : null;
    static bool Blends(IReadOnlyDictionary<string, object> keys) => keys.TryGetValue("road_edge_blend", out var v) && v is true;
    static float Cm(Toml cfg, string key) => (float)cfg.Num("textured", key) * 100;

    /// The road's edges, before the road is split by look. Null without a road_edge in any look (or for DR2 stages).
    public static RoadEdges? Find(StageBuild.Ir ir, Toml cfg, Visuals.Options opt, ProcMesh.Section road, ProcMesh.Section terrain,
                                  Dictionary<string, GroundLooks.Lining> linings)
    {
        if (!ir.FromProducer || !opt.Textured || opt.Dr2 || opt.Ground != "collision") return null;
        if (!cfg.Sections().Any(s => s.StartsWith("textured") && (cfg[s].ContainsKey("road_edge") || cfg[s].ContainsKey("road_edge_ground") || Blends(cfg[s])))) return null;
        var not = Names(cfg, "road_edge_not_over");
        var looks = linings.Values.Distinct().ToList();
        var e = new RoadEdges();
        e._not = not;

        // the edges one road triangle has and no other, in its direction; a painted line's triangles are road
        var open = new Dictionary<(Vector3, Vector3), bool>();
        foreach (var s in looks.Where(l => l.Name == "paint").Select(l => l.Section).Prepend(road))
            foreach (var (a, b) in Edges(s)) { if (!open.Remove((b, a))) open[(a, b)] = false; }
        // the ground's triangles run the same way round, so along a shared edge the other way
        foreach (var s in looks.Where(l => !not.Contains(l.Name)).Select(l => l.Section).Prepend(terrain))
            foreach (var (a, b) in Edges(s)) if (open.ContainsKey((b, a))) open[(b, a)] = true;
        foreach (var ((a, b), ground) in open) e._segs.Add(new Seg { A = a, B = b, Ground = ground });
        e.Chain();
        e.Index();
        return e;
    }

    static HashSet<string> Names(Toml cfg, string key) =>
        cfg["textured"].TryGetValue(key, out var v) && v is object[] names ? names.OfType<string>().ToHashSet() : [];

    /// With the native ground and a worn edge on the stage's own road look: the codes drawn as the ground around them.
    public static void OpenGround(Dictionary<string, GroundLooks.Lining> linings, Toml cfg, Visuals.Options opt)
    {
        if (opt.NativeGround is null || opt.Ground != "collision" || Key(cfg, "road_edge_ground") is null && !Blends(cfg["textured"])) return;
        foreach (var code in Names(cfg, "road_edge_open_codes")) linings.Remove(code);
    }

    static IEnumerable<(Vector3, Vector3)> Edges(ProcMesh.Section s)
    {
        for (int t = 0; t + 2 < s.Idx.Count; t += 3)
        {
            Vector3 a = s.Pos[(int)s.Idx[t]], b = s.Pos[(int)s.Idx[t + 1]], c = s.Pos[(int)s.Idx[t + 2]];
            yield return (a, b); yield return (b, c); yield return (c, a);
        }
    }

    /// The segments joined end to end into lines, so "along" runs on from one to the next.
    void Chain()
    {
        var from = new Dictionary<Vector3, List<int>>();
        var into = new HashSet<Vector3>();
        for (int i = 0; i < _segs.Count; i++)
        {
            (from.TryGetValue(_segs[i].A, out var l) ? l : from[_segs[i].A] = new()).Add(i);
            into.Add(_segs[i].B);
        }
        foreach (int first in Enumerable.Range(0, _segs.Count).OrderBy(i => into.Contains(_segs[i].A)))   // open ends first, then rings
        {
            if (_segs[first].Chain >= 0) continue;
            var chain = new List<int>(); float at = 0;
            for (int i = first; i >= 0;)
            {
                var s = _segs[i];
                (s.Chain, s.At, s.From) = (_chains.Count, chain.Count, at);
                chain.Add(i); at += Vector2.Distance(XY(s.A), XY(s.B));
                i = from.TryGetValue(s.B, out var next) ? next.Where(k => _segs[k].Chain < 0).DefaultIfEmpty(-1).First() : -1;
            }
            _chains.Add(chain);
        }
    }

    static Vector2 XY(Vector3 v) => new(v.X, v.Y);
    static int Cell(float x) => (int)MathF.Floor(x / Reach);

    void Index()
    {
        for (int i = 0; i < _segs.Count; i++)
        {
            var (a, b) = (XY(_segs[i].A), XY(_segs[i].B));
            var (mn, mx) = (Vector2.Min(a, b), Vector2.Max(a, b));
            for (int x = Cell(mn.X); x <= Cell(mx.X); x++)
                for (int y = Cell(mn.Y); y <= Cell(mx.Y); y++)
                    (_cells.TryGetValue((x, y), out var l) ? l : _cells[(x, y)] = new()).Add(i);
        }
    }

    (float dist, float along) To(int seg, Vector2 p)
    {
        var s = _segs[seg]; var a = XY(s.A); var d = XY(s.B) - a; float len2 = d.LengthSquared();
        float f = len2 > 0 ? Math.Clamp(Vector2.Dot(p - a, d) / len2, 0, 1) : 0;
        return (Vector2.Distance(p, a + d * f), s.From + f * MathF.Sqrt(len2));
    }

    /// The nearest edge within Reach: its distance in plan (cm) and segment, else (Reach, -1).
    (float dist, int seg) Nearest(Vector3 p)
    {
        var q = XY(p); var best = (Reach, -1);
        for (int x = Cell(p.X) - 1; x <= Cell(p.X) + 1; x++)
            for (int y = Cell(p.Y) - 1; y <= Cell(p.Y) + 1; y++)
                if (_cells.TryGetValue((x, y), out var l))
                    foreach (int i in l) if (To(i, q).dist is var d && d < best.Item1) best = (d, i);
        return best;
    }

    /// How far along its edge (cm) a point is: the foot near segment `seg`, along the same line.
    float Along(Vector3 p, int seg)
    {
        var chain = _chains[_segs[seg].Chain]; int at = _segs[seg].At; var best = (dist: float.MaxValue, along: 0f);
        for (int k = Math.Max(0, at - 8); k <= Math.Min(chain.Count - 1, at + 8); k++)
            if (To(chain[k], XY(p)) is var t && t.dist < best.dist) best = t;
        return best.along;
    }

    internal sealed record Strip(string Name, string Material, ProcMesh.Section Section);

    /// A band of the strip: from Lo to Hi out from the edge (cm, inside the road below 0), the mask's line (U Line) at At,
    /// wandering up to Wander either way.
    /// Material null: one for each ground (Stones into it).
    sealed record Band(string Name, string? Material, Stones? Stones, float Lo, float Hi, float At, float Wander, float Line = Line);

    /// The mask's U where its first texture ends.
    const float Line = 0.2f;
    /// A road triangle whose middle is this much further (cm) from the edge than its corners is cut up for the blend.
    const float Hump = 10;
    /// How far inside its own line (cm) the second band takes over from the first: the first is all stones there.
    const float Overlap = 15;

    sealed class Drawn
    {
        public readonly ProcMesh.Section S = new();
        public readonly List<Vector2> Uv = new();    // per corner
        public readonly Dictionary<(Vector3, Vector2), uint> Map = new();
        public readonly List<bool> Rim = new();      // on the strip's outer lines, per vertex
    }

    /// A corner of a cut triangle: its place between the triangle's vertices I and J, its signed distance from the edge
    /// (cm, the road's side below 0).
    readonly record struct Corner(int I, int J, float S, Vector3 P, Vector3 N, float D);

    /// The look's bands, inner first; none without its keys (or, for the outer one, without the native ground's grass).
    static List<Band> Bands(string style, Toml cfg, Mic mic, IEnumerable<Ground> grounds)
    {
        var first = grounds.First();
        float inset = Cm(cfg, "road_edge_inset_m"), outer = Cm(cfg, "road_edge_width_m") - inset, rim = Cm(cfg, "road_edge_rim_m");
        var bands = new List<Band>();
        if (Blends(cfg["textured"]))
        {
            var own = new Stones("", 0, null, cfg.Str("textured", "road"), cfg.Num("textured", "road_edge_blend_gain"),
                cfg.Arr("textured", "road_edge_blend_mix").Select(Convert.ToSingle).ToArray());
            float from0 = -Cm(cfg, "road_edge_blend_inset_m"), wander = Cm(cfg, "road_edge_wander_m");
            if (grounds.Any(g => mic($"edge_{style}_{g.Name}", own, g) is not null))
                bands.Add(new Band("road:verge_" + style, null, own, from0, from0 + Cm(cfg, "road_edge_blend_width_m"), from0 - wander, wander, 0));
            return bands;
        }
        string? edge = Key(cfg, "road_edge"), ground = Key(cfg, "road_edge_ground");
        var stones = ground is null ? null : new Stones(ground, cfg.Num("textured", "road_edge_ground_tile_m"),
            cfg["textured"].TryGetValue("road_edge_ground_tint", out var t) && t is object[] rgb ? rgb.Select(Convert.ToSingle).ToArray() : null);
        var verge = stones is null || mic($"edge_{style}_{first.Name}", stones, first) is null ? null : stones;
        float from = edge is null ? -inset : rim - Overlap;
        if (edge is not null) bands.Add(new Band("road:edge_" + style, edge, null, -inset, verge is null ? outer : from, 0, Cm(cfg, "road_edge_wear_m")));
        if (verge is not null) bands.Add(new Band("road:verge_" + style, null, verge, from, outer, rim, Cm(cfg, "road_edge_wander_m")));
        return bands;
    }

    /// The strips cut out of the roads (every look's section with its config) and the ground's sections, in place.
    public List<Strip> Cut(StageBuild.Ir ir, StageBuild.Placement pl, IReadOnlyList<(string style, Toml cfg, ProcMesh.Section s)> roads,
                           IReadOnlyList<Ground> grounds, Mic mic, JsonObject report)
    {
        var bands = roads.Select(r => Bands(r.style, r.cfg, mic, grounds.Where(g => !_not.Contains(g.Name)))).ToList();
        // the ground at each edge, for the road's side of it
        var ends = _segs.Select(s => s.A).ToHashSet(); var at = new Dictionary<Vector3, int>();
        for (int i = 0; i < grounds.Count; i++)
            if (!_not.Contains(grounds[i].Name))
                foreach (uint v in grounds[i].Section.Idx) if (grounds[i].Section.Pos[(int)v] is var p && ends.Contains(p)) at.TryAdd(p, i);
        foreach (var s in _segs) s.Look = at.GetValueOrDefault(s.A, 0);
        // an edge's look is that of the road triangle on it: none where the looks are mixed (its triangle was cut up)
        var styleAt = new Dictionary<(Vector3, Vector3), int>();
        for (int i = 0; i < roads.Count; i++)
            if (bands[i].Count > 0)
                foreach (var edge in Edges(roads[i].s)) styleAt[edge] = i;
        foreach (var s in _segs) s.Style = s.Ground && styleAt.TryGetValue((s.A, s.B), out int i) ? i : -1;

        var drawn = new Dictionary<(int style, int band, int look), Drawn>();
        // a ground without a material of its own takes the first one's; beside a blend it gets no strip (-1)
        var mics = new Dictionary<(int style, int look), string?>();
        int LookOf(int style, int look)
        {
            if (bands[style][^1].Stones is not { } stones) return 0;
            if (!mics.TryGetValue((style, look), out var m)) mics[(style, look)] = m = mic($"edge_{roads[style].style}_{grounds[look].Name}", stones, grounds[look]);
            return m is not null ? look : stones.Road is null ? 0 : -1;
        }
        foreach (var r in roads) CutSection(r.s, null, roads, bands, drawn, LookOf);
        for (int i = 0; i < grounds.Count; i++)
            if (!_not.Contains(grounds[i].Name)) CutSection(grounds[i].Section, i, roads, bands, drawn, LookOf);

        var result = new List<Strip>(); var rep = new JsonArray();
        foreach (var ((i, b, look), d) in drawn.OrderBy(x => x.Key))
        {
            var band = bands[i][b];
            string name = band.Stones is null ? band.Name : $"{band.Name}_{grounds[look].Name}";
            string material = band.Material ?? mic($"edge_{roads[i].style}_{grounds[look].Name}", band.Stones!, grounds[look])!;
            Normals(d.S, d.Rim);
            RoadUv.Apply(ir, pl, roads[i].cfg, d.S);   // UV1..UV3 and the colour as the road's; it may copy vertices, never triangles
            for (int c = 0; c < d.S.Idx.Count; c++) d.S.Uv[(int)d.S.Idx[c]] = d.Uv[c];
            Compact(d.S);
            result.Add(new Strip(name, material, d.S));
            rep.Add(new JsonObject { ["name"] = name, ["material"] = material, ["from_m"] = band.Lo / 100, ["to_m"] = band.Hi / 100,
                                     ["triangles"] = d.S.Idx.Count / 3, ["vertices"] = d.S.Pos.Count });
        }
        double Length(Func<Seg, bool> of) => Math.Round(_segs.Where(of).Sum(x => Vector2.Distance(XY(x.A), XY(x.B))) / 100.0);
        var lengths = new JsonObject(Enumerable.Range(0, roads.Count).Select(i => KeyValuePair.Create(roads[i].style, (JsonNode?)Length(x => x.Style == i))));
        double none = Length(x => x.Style < 0);
        report["road_edges"] = new JsonObject { ["strips"] = rep, ["edge_m"] = lengths, ["edge_without_strip_m"] = none };
        Console.WriteLine($"visuals: road edges: {string.Join(", ", lengths.Select(x => $"{x.Key} {x.Value} m"))}, {none:0} m without a strip; " +
                          string.Join(", ", rep.Select(x => $"{x!["name"]} {x["triangles"]} triangles")));
        return result;
    }

    /// ground: which of the grounds the section is; null: a road.
    void CutSection(ProcMesh.Section s, int? ground, IReadOnlyList<(string style, Toml cfg, ProcMesh.Section s)> roads, List<List<Band>> bands,
                    Dictionary<(int, int, int), Drawn> drawn, Func<int, int, int> lookOf)
    {
        bool road = ground is null;
        var near = s.Pos.Select(Nearest).ToList();
        if (road) SplitHumps(s, near, seg => _segs[seg].Style is >= 0 and var i && bands[i][0].Stones?.Road is not null);
        var keep = new List<uint>(s.Idx.Count);
        var added = new Dictionary<(int, int, float), uint>();
        for (int t = 0; t + 2 < s.Idx.Count; t += 3)
        {
            int[] v = [(int)s.Idx[t], (int)s.Idx[t + 1], (int)s.Idx[t + 2]];
            void KeepAll() { foreach (int i in v) keep.Add((uint)i); }
            var (dist, seg) = Nearest((s.Pos[v[0]] + s.Pos[v[1]] + s.Pos[v[2]]) / 3);
            int style = seg < 0 ? -1 : _segs[seg].Style;
            if (style < 0) { KeepAll(); continue; }
            var of = bands[style]; float lo = of[0].Lo, hi = of[^1].Hi, width = hi - lo;
            // a corner whose own edge takes no strip (or another look's): this triangle is left whole
            if (v.Any(i => near[i].dist < width && near[i].seg >= 0 && _segs[near[i].seg].Style != style)) { KeepAll(); continue; }
            float Signed(float d)
            {
                if (road) d = -d;
                foreach (var b in of) { if (MathF.Abs(d - b.Lo) < Snap) return b.Lo; if (MathF.Abs(d - b.Hi) < Snap) return b.Hi; }
                return d;
            }
            var tri = v.Select(i => new Corner(i, i, 0, s.Pos[i], Unit(s.Nrm[i]), Signed(near[i].dist))).ToArray();
            float min = tri.Min(c => c.D), max = tri.Max(c => c.D);
            if (max <= lo || min >= hi) { KeepAll(); continue; }
            if (of[0].Stones?.Road is not null && lookOf(style, ground ?? _segs[seg].Look) < 0) { KeepAll(); continue; }
            // every corner on the edge, its middle not: a triangle across the road, not beside its edge
            if (road && min > lo && dist > -lo) { KeepAll(); continue; }
            foreach (var (from, to) in new[] { (float.MinValue, lo), (hi, float.MaxValue) })   // what is left on either side
            {
                var rest = Slice(tri, from, to);
                for (int k = 1; k + 1 < rest.Count; k++)
                    foreach (var c in new[] { rest[0], rest[k], rest[k + 1] }) keep.Add(Vertex(s, c, added));
            }
            float repeat = Cm(roads[style].cfg, "road_edge_along_m"), wave = Cm(roads[style].cfg, "road_edge_wander_every_m"), mask = Cm(roads[style].cfg, "road_edge_mask_m");
            for (int n = 0; n < of.Count; n++)
            {
                var b = of[n];
                float every = b.Stones?.Road is not null ? Cm(roads[style].cfg, "road_uv0_along_m") : repeat;   // a blend's gravels repeat as the road's
                var part = Slice(tri, b.Lo, b.Hi);
                if (part.Count < 3) continue;
                int look = b.Stones is null ? 0 : lookOf(style, ground ?? _segs[seg].Look);
                if (!drawn.TryGetValue((style, n, look), out var to)) drawn[(style, n, look)] = to = new Drawn();
                var ring = part.Select(c =>
                {
                    float along = Along(c.P, seg), at = b.At + b.Wander * Wander(along / wave, _segs[seg].Chain * 2 + n);
                    return (c, uv: new Vector2(Math.Clamp(b.Line + (c.D - at) / mask, 0, 1), along / every));
                }).ToList();
                for (int k = 1; k + 1 < ring.Count; k++)
                    foreach (var (c, uv) in new[] { ring[0], ring[k], ring[k + 1] })
                    {
                        if (!to.Map.TryGetValue((c.P, uv), out uint i))
                        {
                            to.Map[(c.P, uv)] = i = (uint)to.S.Pos.Count;
                            to.S.Pos.Add(c.P); to.S.Nrm.Add(c.N); to.S.Uv.Add(uv); to.Rim.Add(c.D == lo || c.D == hi);
                        }
                        to.S.Idx.Add(i); to.Uv.Add(uv);
                    }
            }
        }
        s.Idx.Clear(); s.Idx.AddRange(keep);
        Compact(s);
    }

    /// Road triangles with their corners on or near the edge and their middle well inside (a ragged edge, a narrow track), cut
    /// in three at the middle: by the corners alone the blend would be the edge's all over them.
    void SplitHumps(ProcMesh.Section s, List<(float dist, int seg)> near, Func<int, bool> blends)
    {
        for (int t = 0, n = s.Idx.Count; t + 2 < n; t += 3)
        {
            int a = (int)s.Idx[t], b = (int)s.Idx[t + 1], c = (int)s.Idx[t + 2];
            var mid = Nearest((s.Pos[a] + s.Pos[b] + s.Pos[c]) / 3);
            if (mid.seg < 0 || !blends(mid.seg) || mid.dist < (near[a].dist + near[b].dist + near[c].dist) / 3 + Hump) continue;
            int at = s.Pos.Count;
            void Mix(List<Vector2> l) { if (l.Count == at) l.Add((l[a] + l[b] + l[c]) / 3); }
            Mix(s.Uv); Mix(s.Uv1); Mix(s.Uv2); Mix(s.Uv3);
            if (s.Tan.Count == at) s.Tan.Add((s.Tan[a] + s.Tan[b] + s.Tan[c]) / 3);
            s.Nrm.Add(Unit(s.Nrm[a] + s.Nrm[b] + s.Nrm[c])); s.Pos.Add((s.Pos[a] + s.Pos[b] + s.Pos[c]) / 3);
            near.Add(mid);
            s.Idx[t + 2] = (uint)at;
            s.Idx.AddRange([(uint)b, (uint)c, (uint)at, (uint)c, (uint)a, (uint)at]);
        }
    }

    /// The part of a triangle from `from` to `to` out from the edge, in its own turn; empty when it only touches it.
    static List<Corner> Slice(Corner[] tri, float from, float to)
    {
        var part = new List<Corner>(5);
        if (!tri.Any(c => c.D > from) || !tri.Any(c => c.D < to)) return part;
        for (int k = 0; k < 3; k++)
        {
            Corner p = tri[k], q = tri[(k + 1) % 3];
            if (p.D >= from && p.D <= to) part.Add(p);
            foreach (float cut in p.D < q.D ? new[] { from, to } : [to, from])
            {
                if ((p.D - cut) * (q.D - cut) >= 0 || float.Abs(cut) == float.MaxValue) continue;
                // from the same end whichever triangle asks, so both get the same point
                var (a, b) = p.I < q.I ? (p, q) : (q, p);
                float f = (cut - a.D) / (b.D - a.D);
                part.Add(new Corner(a.I, b.I, f, Vector3.Lerp(a.P, b.P, f), Unit(Vector3.Lerp(a.N, b.N, f)), cut));
            }
        }
        return part;
    }

    /// A smooth wander between -1 and 1 along a line (x in waves), the same for the same line.
    static float Wander(float x, int line)
    {
        static float At(int i, int line)
        {
            unchecked
            {
                uint h = (uint)(i * 374761393 + line * 668265263 + 1442695041);
                h = (h ^ (h >> 13)) * 1274126177u; h ^= h >> 16;
                return (h & 0xFFFFFF) / (float)0x800000 - 1;
            }
        }
        float Noise(float y, int l) { int i = (int)MathF.Floor(y); float f = y - i; f = f * f * (3 - 2 * f); return At(i, l) * (1 - f) + At(i + 1, l) * f; }
        return 0.65f * Noise(x, line) + 0.35f * Noise(x * 2.3f, line + 7919);
    }

    static Vector3 Unit(Vector3 n) => n.LengthSquared() > 0 ? Vector3.Normalize(n) : Vector3.UnitZ;

    /// A corner as a vertex of the section it was cut from: its own, or one between two of them.
    static uint Vertex(ProcMesh.Section s, Corner c, Dictionary<(int, int, float), uint> added)
    {
        if (c.I == c.J) return (uint)c.I;
        if (added.TryGetValue((c.I, c.J, c.S), out uint known)) return known;
        int n = s.Pos.Count;
        void Mix(List<Vector2> l) { if (l.Count == n) l.Add(Vector2.Lerp(l[c.I], l[c.J], c.S)); }
        Mix(s.Uv); Mix(s.Uv1); Mix(s.Uv2); Mix(s.Uv3);
        if (s.Tan.Count == n) s.Tan.Add(Vector3.Lerp(s.Tan[c.I], s.Tan[c.J], c.S));
        s.Nrm.Add(c.N); s.Pos.Add(c.P);
        return added[(c.I, c.J, c.S)] = (uint)n;
    }

    /// Drops the vertices no triangle has any more.
    static void Compact(ProcMesh.Section s)
    {
        int n = s.Pos.Count; var to = new int[n]; Array.Fill(to, -1); var order = new List<int>();
        for (int c = 0; c < s.Idx.Count; c++)
        {
            int v = (int)s.Idx[c];
            if (to[v] < 0) { to[v] = order.Count; order.Add(v); }
            s.Idx[c] = (uint)to[v];
        }
        void Pick<T>(List<T> l) { if (l.Count != n) return; var k = order.Select(i => l[i]).ToList(); l.Clear(); l.AddRange(k); }
        Pick(s.Nrm); Pick(s.Uv); Pick(s.Uv1); Pick(s.Uv2); Pick(s.Uv3); Pick(s.Tan); Pick(s.Pos);
    }

    /// The strip's normals smoothed across the road's edge (each side's were its own section's); on its two rims as the
    /// road's and the ground's, so the light does not change there.
    static void Normals(ProcMesh.Section s, List<bool> rim)
    {
        var sum = new Dictionary<Vector3, Vector3>();
        for (int t = 0; t + 2 < s.Idx.Count; t += 3)
        {
            Vector3 a = s.Pos[(int)s.Idx[t]], b = s.Pos[(int)s.Idx[t + 1]], c = s.Pos[(int)s.Idx[t + 2]];
            var n = Vector3.Cross(b - a, c - a); if (n.Z < 0) n = -n;
            foreach (var p in new[] { a, b, c }) sum[p] = sum.GetValueOrDefault(p) + n;
        }
        for (int i = 0; i < s.Pos.Count; i++) if (!rim[i]) s.Nrm[i] = Unit(sum[s.Pos[i]]);
    }
}
