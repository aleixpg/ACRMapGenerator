using System.Numerics;

namespace AcrRef;

/// fork extension (IR stages, ACRMapGenerator): the native ground's textures run into each other near the road
/// (`blend = true` in [native_ground]; the app's 2 · Terrain, Ground look). A ground triangle has one opaque texture
/// (M_Simple), so where grass meets dirt or rock there is a hard edge as jagged as the triangles are big. Here, within
/// blend_reach_m of the centre line:
///   - each point gets how much of it is rock (the IR's _ROCK in collision.glb, ACRMapGenerator's [rock_slopes]; without
///     it 1 at the corners of a rock triangle, 0 elsewhere; and the slope about slope_rock_deg) and how much is dirt (the
///     slope about slope_dirt_deg), both changing over a band instead of at once;
///   - the triangles of a band are split at the middle of their sides until neighbours are one step apart (Refine). A
///     side is split for both its triangles, the verge's and the road's beside the ground too (Follow), so there are no
///     cracks, and the ground keeps its shape;
///   - each is drawn with one of Steps - 1 ready-mixed textures (Visuals.NativeGroundBlend.cs) of its step.
/// It comes after the classes are parted (Classify, along smooth lines: NativeGround.Borders.cs) and the road's worn edge is
/// cut out of them (RoadEdges): the points' shares are found first, on the whole ground (Bands), and go through those cuts as
/// its UV0, which nothing needs until the sections get their own. Farther out the ground stays as those left it.
/// Only what is drawn: the car drives on the Stage IR's collision mesh as before.
internal static partial class NativeGround
{
    public const int Steps = 6;   // from one texture to the next: Steps - 1 mixed ones between
    const float DirtBand = 6, RockBand = 5, RockEarly = 2.5f;   // degrees: half of each band; rock's starts early, or little of it is left
    const int SlopeSmooth = 3;                                  // times each point's slope is averaged with its neighbours'
    const float ShareFrom = 0.2f, ShareTo = 0.8f;               // of the rock's share of the ground round a point (its edge: 0.5)
    const float WanderDeg = 2.2f, WanderShare = 0.12f;          // the bands wander by so much, or their steps show as lines

    internal sealed record BlendConfig(double ReachM, float SideCm, int MaxExtra);

    /// The config's blend, null when off.
    public static BlendConfig? BlendOf(Config cfg)
    {
        var t = Toml.Load(cfg.Path);
        t.Overlay("native_ground", "stage");
        var s = t["native_ground"];
        if (!s.TryGetValue("blend", out var on) || on is not (true or double and not 0)) return null;
        double Num(string key, double or) => s.TryGetValue(key, out var v) && v is double d ? d : or;
        return new BlendConfig(Num("blend_reach_m", 30), (float)(Num("blend_side_m", 0.5) * 100), (int)Num("blend_max_extra_triangles", 600000));
    }

    /// The ground's triangles together, points at one place taken as one (Weld).
    internal sealed class Mesh
    {
        public List<Vector3> Pos = [], Nrm = [];
        public List<float> Rock = [], Dirt = [];   // in their bands: 0 (none) to 1 (all), and beyond
        public List<float> Metres = [];            // from the centre line; far ones only as "far"
        public List<sbyte> Look = [];              // which rock, -1: none near
        public List<(int a, int b, int c, short of)> Tri = [];   // of: the rock's look when it is rock by its code, else ~ its ground section's number
        public Dictionary<(int, int), int> Middle = [];   // each side split (its ends, the lower first) -> the point in its middle
        public Dictionary<(int, int, int), int> At = [];  // the point at each place (Key)
    }

    internal static (int, int, int) Key(Vector3 p) => ((int)MathF.Round(p.X * 5), (int)MathF.Round(p.Y * 5), (int)MathF.Round(p.Z * 5));   // 2 mm

    const float Near = 0.05f;   // cm

    /// The point at a place, or one within Near of it: two sections cut on a side they share differ by a rounding.
    static bool Find(Dictionary<(int, int, int), int> at, Vector3 p, out int v)
    {
        if (at.TryGetValue(Key(p), out v)) return true;
        for (int x = -1; x <= 1; x++)
            for (int y = -1; y <= 1; y++)
                for (int z = -1; z <= 1; z++)
                    if ((x, y, z) != (0, 0, 0) && Key(p + new Vector3(x, y, z) * Near) is var k && k != Key(p) && at.TryGetValue(k, out v)) return true;
        return false;
    }

    /// How far a value is through its band: 0 before it, 1 past it.
    static float Through(float v, float middle, float half) => (v - middle) / (2 * half) + 0.5f;

    /// Each point's shares, put in the sections' UV0 (rock, dirt; in their bands, as Mesh has them): by its slope, smoothed
    /// over its neighbours, and its rock. ground: what is drawn by its slope; rocks: the codes that are rock.
    internal static void Bands(Config cfg, IReadOnlyList<ProcMesh.Section> ground, IReadOnlyList<ProcMesh.Section> rocks)
    {
        var at = new Dictionary<(int, int, int), int>();
        var nrm = new List<Vector3>(); var share = new List<float>(); var isRock = new List<bool>();
        var tri = new List<(int a, int b, int c)>();
        var ids = new List<(ProcMesh.Section s, int[] id)>();
        foreach (var s in ground.Concat(rocks))
        {
            bool rocky = ids.Count >= ground.Count;
            var id = new int[s.Pos.Count];
            for (int i = 0; i < id.Length; i++)
            {
                var k = Key(s.Pos[i]);
                if (!at.TryGetValue(k, out id[i])) { at[k] = id[i] = nrm.Count; nrm.Add(Vector3.Zero); share.Add(-1); isRock.Add(false); }
                if (i < s.Rock.Count) share[id[i]] = Math.Max(share[id[i]], s.Rock[i]);
                if (rocky) isRock[id[i]] = true;
            }
            for (int t = 0; t + 2 < s.Idx.Count; t += 3)
            {
                var (i, j, k) = ((int)s.Idx[t], (int)s.Idx[t + 1], (int)s.Idx[t + 2]);
                var (a, b, c) = (id[i], id[j], id[k]);
                if (a == b || b == c || a == c) continue;
                tri.Add((a, b, c));
                var up = Vector3.Cross(s.Pos[k] - s.Pos[i], s.Pos[j] - s.Pos[i]);   // as Visuals.AddTri winds and sums them
                nrm[a] += up; nrm[b] += up; nrm[c] += up;
            }
            ids.Add((s, id));
        }
        int n = nrm.Count;
        for (int i = 0; i < n; i++) nrm[i] = nrm[i] == Vector3.Zero ? Vector3.UnitZ : Vector3.Normalize(nrm[i]);

        // the slope of the hillside, not of each bump the LiDAR has: those would break the bands into specks
        var smooth = nrm.ToArray();
        for (int time = 0; time < SlopeSmooth; time++)
        {
            var last = time == 0 ? nrm.ToArray() : smooth.Select(Vector3.Normalize).ToArray();
            smooth = last.ToArray();
            foreach (var (a, b, c) in tri)
            {
                smooth[a] += last[b] + last[c]; smooth[b] += last[a] + last[c]; smooth[c] += last[a] + last[b];
            }
        }
        double dirt = SlopeOf(cfg, "dirt"), rock = SlopeOf(cfg, "rock");
        var bands = new Vector2[n];
        for (int i = 0; i < n; i++)
        {
            float deg = MathF.Acos(Math.Clamp(Vector3.Normalize(smooth[i]).Z, -1, 1)) * 180 / MathF.PI;
            float of = share[i] >= 0 ? share[i] : isRock[i] ? 1 : 0;
            float byShare = Through(of, (ShareFrom + ShareTo) / 2, (ShareTo - ShareFrom) / 2);
            float bySlope = rock < 90 ? Through(deg, (float)rock - RockEarly, RockBand) : -1;
            bands[i] = new(Math.Max(byShare, bySlope), dirt < 90 ? Through(deg, (float)dirt, DirtBand) : -1);
        }
        foreach (var (s, id) in ids) { s.Uv.Clear(); s.Uv.AddRange(id.Select(i => bands[i])); }
    }

    /// The ground's and the rock's sections (their numbers: Look) in one mesh, with the shares Bands gave them.
    internal static Mesh Weld(IReadOnlyList<ProcMesh.Section> ground, IReadOnlyList<ProcMesh.Section> rocks, Func<Vector2, double> metres, double reach)
    {
        var m = new Mesh();
        void Take(ProcMesh.Section s, int look, int of)
        {
            var id = new int[s.Pos.Count];
            for (int i = 0; i < id.Length; i++)
            {
                if (!Find(m.At, s.Pos[i], out id[i]))
                {
                    m.At[Key(s.Pos[i])] = id[i] = m.Pos.Count;
                    m.Pos.Add(s.Pos[i]); m.Nrm.Add(s.Nrm[i]); m.Rock.Add(s.Uv[i].X); m.Dirt.Add(s.Uv[i].Y); m.Look.Add(-1);
                }
                if (look >= 0) m.Look[id[i]] = (sbyte)look;
            }
            for (int t = 0; t + 2 < s.Idx.Count; t += 3)
            {
                var (a, b, c) = (id[s.Idx[t]], id[s.Idx[t + 1]], id[s.Idx[t + 2]]);
                if (a != b && b != c && a != c) m.Tri.Add((a, b, c, (short)of));
            }
        }
        for (int i = 0; i < ground.Count; i++) Take(ground[i], -1, ~i);
        for (int i = 0; i < rocks.Count; i++) Take(rocks[i], i, i);
        var far = new float[m.Pos.Count];
        Parallel.For(0, far.Length, i => far[i] = (float)metres(new Vector2(m.Pos[i].X, m.Pos[i].Y)));
        m.Metres.AddRange(far);
        SpreadLooks(m, (float)reach);
        return m;
    }

    static double SlopeOf(Config cfg, string cls) => cfg.Classes.TryGetValue(cls, out var c) && c.SlopeDeg is { } d ? d : 90;

    /// The points of the bands round the rock take the look of the rock beside them.
    static void SpreadLooks(Mesh m, float reach)
    {
        var near = m.Tri.Where(t => (m.Look[t.a] < 0 || m.Look[t.b] < 0 || m.Look[t.c] < 0) && m.Metres[t.a] <= reach + 10
                                    && Math.Max(m.Rock[t.a], Math.Max(m.Rock[t.b], m.Rock[t.c])) > -0.5f).ToList();
        for (int round = 0; round < 12; round++)
        {
            bool more = false;
            foreach (var (a, b, c, _) in near)
            {
                var look = Math.Max(m.Look[a], Math.Max(m.Look[b], m.Look[c]));
                if (look < 0) continue;
                foreach (var v in (ReadOnlySpan<int>)[a, b, c]) if (m.Look[v] < 0) { m.Look[v] = look; more = true; }
            }
            if (!more) return;
        }
    }

    static float Clamp01(float v) => Math.Clamp(v, 0, 1);

    /// Whether a side is split: within reach at both ends, and longer than sideCm with its ends more than a step apart, or
    /// longer than two of them anywhere in a band (a wall's tall triangles, whose ends are alike, showed as spikes). Grass
    /// and dirt differ less than rock does from either, and there is far more of them: two steps, and sides twice as long.
    internal static bool Splits(Mesh m, int a, int b, float sideCm, float reach)
    {
        if (m.Metres[a] > reach || m.Metres[b] > reach) return false;
        float rock = Math.Abs(Clamp01(m.Rock[a]) - Clamp01(m.Rock[b]));
        float dirt = Math.Min(m.Rock[a], m.Rock[b]) >= 1 ? 0 : Math.Abs(Clamp01(m.Dirt[a]) - Clamp01(m.Dirt[b]));
        bool In(List<float> v) => Math.Max(v[a], v[b]) > 0 && Math.Min(v[a], v[b]) < 1;
        bool inRock = In(m.Rock), inDirt = Math.Min(m.Rock[a], m.Rock[b]) < 1 && In(m.Dirt);
        if (!inRock && !inDirt) return false;
        float side = Vector3.Distance(m.Pos[a], m.Pos[b]);
        return inRock && side > (rock * Steps > 1 ? sideCm : 2 * sideCm) || inDirt && side > (dirt * Steps > 2 ? 2 * sideCm : 4 * sideCm);
    }

    static (int, int) Side(int a, int b) => a < b ? (a, b) : (b, a);

    /// Splits the sides (Splits) until none is left to; returns how many triangles that added, or -1 past max (the mesh
    /// then half done, of no use). With a side its triangle's longest is split too (Rivara's bisection): without that a
    /// long side left whole beside a band gathers ever thinner triangles.
    internal static int Refine(Mesh m, float sideCm, float reach, int max)
    {
        int first = m.Tri.Count;
        while (true)
        {
            var want = new HashSet<(int, int)>();
            var touched = new bool[m.Pos.Count];
            bool Want(int a, int b) { if (!want.Add(Side(a, b))) return false; touched[a] = touched[b] = true; return true; }
            foreach (var (a, b, c, _) in m.Tri)
            {
                if (Math.Min(m.Metres[a], Math.Min(m.Metres[b], m.Metres[c])) > reach) continue;
                if (Splits(m, a, b, sideCm, reach)) Want(a, b);
                if (Splits(m, b, c, sideCm, reach)) Want(b, c);
                if (Splits(m, c, a, sideCm, reach)) Want(c, a);
            }
            if (want.Count == 0) return m.Tri.Count - first;
            bool Marked(int a, int b) => touched[a] && touched[b] && want.Contains(Side(a, b));
            // the longest of a triangle's sides, the same for both triangles of a side (two as long: by their points' numbers)
            (float, (int, int)) Length(int a, int b) => (Vector3.DistanceSquared(m.Pos[a], m.Pos[b]), Side(a, b));
            for (bool more = true; more;)
            {
                more = false;
                foreach (var (a, b, c, _) in m.Tri)
                {
                    if (!(Marked(a, b) || Marked(b, c) || Marked(c, a))) continue;
                    var (x, y, z) = (Length(a, b), Length(b, c), Length(c, a));
                    more |= x.CompareTo(y) >= 0 && x.CompareTo(z) >= 0 ? Want(a, b) : y.CompareTo(z) >= 0 ? Want(b, c) : Want(c, a);
                }
            }
            foreach (var (a, b) in want)
            {
                m.Middle[(a, b)] = m.Pos.Count;
                m.Pos.Add((m.Pos[a] + m.Pos[b]) / 2);
                var nrm = m.Nrm[a] + m.Nrm[b];
                m.Nrm.Add(nrm == Vector3.Zero ? m.Nrm[a] : Vector3.Normalize(nrm));
                m.Rock.Add((m.Rock[a] + m.Rock[b]) / 2); m.Dirt.Add((m.Dirt[a] + m.Dirt[b]) / 2);
                m.Metres.Add((m.Metres[a] + m.Metres[b]) / 2); m.Look.Add(Math.Max(m.Look[a], m.Look[b]));
            }
            var next = new List<(int a, int b, int c, short of)>(m.Tri.Count + 2 * want.Count);
            foreach (var (a, b, c, of) in m.Tri)
            {
                if (!(touched[a] && (touched[b] || touched[c]) || touched[b] && touched[c])) { next.Add((a, b, c, of)); continue; }   // most of them
                int Mid(int u, int v) => Marked(u, v) ? m.Middle[Side(u, v)] : -1;
                Cut(a, b, c, Mid(a, b), Mid(b, c), Mid(c, a), (u, v) => Length(u, v), (u, v, w) => next.Add((u, v, w, of)));
            }
            m.Tri = next;
            if (next.Count - first > max) return -1;
        }
    }

    /// A triangle cut at the points on its sides (p on a-b, q on b-c, r on c-a; -1: none), each part wound as it is: in
    /// four with all of them, else in two from its longest cut side, and the part with the other point in two again.
    static void Cut<T>(int a, int b, int c, int p, int q, int r, Func<int, int, T> length, Action<int, int, int> add) where T : IComparable<T>
    {
        int count = (p >= 0 ? 1 : 0) + (q >= 0 ? 1 : 0) + (r >= 0 ? 1 : 0);
        if (count == 0) { add(a, b, c); return; }
        if (count == 3) { add(a, p, r); add(p, b, q); add(r, q, c); add(p, q, r); return; }
        while (p < 0 || q >= 0 && length(b, c).CompareTo(length(a, b)) > 0 || r >= 0 && length(c, a).CompareTo(length(a, b)) > 0)
            (a, b, c, p, q, r) = (b, c, a, q, r, p);
        if (r >= 0) { add(a, p, r); add(p, c, r); } else add(a, p, c);
        if (q >= 0) { add(p, b, q); add(p, q, c); } else add(p, b, c);
    }

    /// A section beside the split ground (the road, its worn edge, a ditch) cut where its sides were split, every number its
    /// vertices have put halfway between their ends'. Returns the triangles added.
    internal static int Follow(Mesh m, ProcMesh.Section s)
    {
        int n = s.Pos.Count, before = s.Idx.Count;
        var id = new List<int>(n);   // each vertex in the mesh, -1: not on the split ground
        foreach (var p in s.Pos) id.Add(Find(m.At, p, out var v) ? v : -1);
        var v3 = new[] { s.Nrm, s.Tan }.Where(l => l.Count == n).ToList();
        var v2 = new[] { s.Uv, s.Uv1, s.Uv2, s.Uv3 }.Where(l => l.Count == n).ToList();
        var made = new Dictionary<(int, int), int>();
        int Mid(int a, int b)
        {
            if (id[a] < 0 || id[b] < 0 || !m.Middle.TryGetValue(Side(id[a], id[b]), out var at)) return -1;
            if (made.TryGetValue(Side(a, b), out var v)) return v;
            made[Side(a, b)] = v = s.Pos.Count;
            s.Pos.Add(m.Pos[at]); id.Add(at);
            foreach (var l in v3) { var x = l[a] + l[b]; l.Add(x == Vector3.Zero ? l[a] : Vector3.Normalize(x)); }
            foreach (var l in v2) l.Add((l[a] + l[b]) / 2);
            if (s.TanFlip.Count == v) s.TanFlip.Add(s.TanFlip[a]);
            if (s.Colors.Count == v) s.Colors.Add(s.Colors[a]);
            return v;
        }
        var todo = new Stack<(int a, int b, int c)>();
        var idx = new List<uint>(before);
        for (int t = 0; t + 2 < before; t += 3)
        {
            todo.Push(((int)s.Idx[t], (int)s.Idx[t + 1], (int)s.Idx[t + 2]));
            while (todo.TryPop(out var x))
            {
                var (p, q, r) = (Mid(x.a, x.b), Mid(x.b, x.c), Mid(x.c, x.a));
                if (p < 0 && q < 0 && r < 0) { idx.Add((uint)x.a); idx.Add((uint)x.b); idx.Add((uint)x.c); }
                else Cut(x.a, x.b, x.c, p, q, r, (u, v) => Vector3.DistanceSquared(s.Pos[u], s.Pos[v]), (u, v, w) => todo.Push((u, v, w)));
            }
        }
        s.Idx.Clear(); s.Idx.AddRange(idx);
        return (idx.Count - before) / 3;
    }

    /// What a triangle is drawn with: a class's texture as it is (Over null), or Over's blended into it (Step of Steps;
    /// Steps: Over alone). Over: a rock look's number, or a class's name.
    internal readonly record struct Paint(string Base, int Look, string? Over, int Step);

    /// The paint of a triangle of the blended mesh within reach; null farther out.
    internal static Paint? PaintOf(Config cfg, Mesh m, (int a, int b, int c, short of) t, float reach)
    {
        var (a, b, c, own) = t;
        if ((m.Metres[a] + m.Metres[b] + m.Metres[c]) / 3 > reach) return null;
        var p = (m.Pos[a] + m.Pos[b] + m.Pos[c]) / 300;   // m
        float wander = MathF.Sin(p.X * 1.9f + 1.3f * MathF.Sin(p.Y * 1.3f)) * MathF.Sin(p.Y * 1.7f + p.Z * 2.1f);
        float slow = MathF.Sin(p.X * 0.45f + 1.3f * MathF.Sin(p.Y * 0.31f)) * MathF.Sin(p.Y * 0.38f + p.Z * 0.5f);
        int Step(float x, float y, float z, float by)
        {
            float mean = (x + y + z) / 3;
            if (Math.Max(x, Math.Max(y, z)) <= 0) return 0;    // outside the band altogether: no wandering into it
            if (Math.Min(x, Math.Min(y, z)) >= 1) return Steps;
            return (int)MathF.Round(Clamp01(mean + by) * Steps);
        }
        int rock = Step(m.Rock[a], m.Rock[b], m.Rock[c], wander * WanderShare / (ShareTo - ShareFrom));
        int dirt = Step(m.Dirt[a], m.Dirt[b], m.Dirt[c], slow * WanderDeg / (2 * DirtBand));
        if (rock > 0)
        {
            int look = own >= 0 ? own : Math.Max(m.Look[a], Math.Max(m.Look[b], m.Look[c]));
            return new Paint(dirt * 2 >= Steps ? "dirt" : cfg.Default, look, look < 0 ? "rock" : "", rock);
        }
        return dirt == 0 ? new Paint(cfg.Default, -1, null, 0) : dirt == Steps ? new Paint("dirt", -1, null, 0) : new Paint(cfg.Default, -1, "dirt", dirt);
    }
}
