using System.Numerics;
using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension (IR stages): the kerbs of ACRMapGenerator's roundabouts (stage.json `kerbs`: closed lines of points,
/// IR frame, along each kerb's road face at the road's height; the island is inside the line) drawn with the game's
/// island kerb: its cross-section swept along each line in its material. Both are the game's own, measured on
/// SM_AlsaceS4SaverneTrack0406islands (its Side / Sidewalk sections, MI_AlsaceTrim1Intersection0406, a trim sheet whose
/// kerb band the profile's V values pick; U along the kerb every KerbUM m); a [kerbs] table in config/visuals.toml
/// overrides them (material, profile, u_m; material = "" for none). The island's ground inside is raised in
/// collision.glb by the generator, so the car meets the kerb; this is what is seen. Without `kerbs` in stage.json
/// nothing is added (DR2 stages and upstream's IRs build as before).
internal static partial class Visuals
{
    const string KerbMaterial = "/Game/Environments/AlsaceS4Saverne/TrimMaterialInstances/MI_AlsaceTrim1Intersection0406";
    /// per face, from the road side inward: (m across from the line, m up, V on the trim sheet) at its two edges; the
    /// face to the road, the top, the face to the island
    static readonly double[] KerbProfile = [0.0, 0.0, 0.997, 0.017, 0.1345, 0.935, 0.017, 0.1345, 0.932, 0.168, 0.147, 0.863,
                                            0.168, 0.147, 0.86, 0.181, 0.015, 0.8];
    const double KerbUM = 2.19;

    /// One section of the kerbs in sections / mats / sectionNames, reported in r["kerbs"]. Named "road:kerbs": road-level
    /// geometry the stage check's road corridor passes as it does the road:<style> sections, since the car meets the
    /// island's raised ground in collision.glb right under each kerb (the islands at a ring's mouth stand inside the
    /// gates' measured width, between the lanes in and out).
    static void AddKerbs(StageBuild.Ir ir, StageBuild.Placement pl, Toml cfg, Options opt, List<ProcMesh.Section> sections,
                         List<int> mats, JsonArray sectionNames, Func<string, string, int> matPath, JsonObject r)
    {
        if (!opt.Textured || opt.Dr2) return;
        if (IrJson.Key(ir, "kerbs")?["lines"] is not JsonArray lines || lines.Count == 0) return;
        var k = cfg["kerbs"];
        var material = k.TryGetValue("material", out var m) && m is string ms ? ms : KerbMaterial;
        if (material.Length == 0) return;
        var prof = k.TryGetValue("profile", out var pv) && pv is object[] pa ? pa.Select(Convert.ToDouble).ToArray() : KerbProfile;
        if (prof.Length == 0 || prof.Length % 6 != 0) throw new InvalidDataException("[kerbs] profile: 6 numbers a face (across m, up m, v; across m, up m, v)");
        float uM = (float)(k.TryGetValue("u_m", out var uv) && uv is double ud ? ud : KerbUM);
        var s = new ProcMesh.Section();
        int drawn = 0, points = 0;
        foreach (var line in lines)
        {
            var arr = line!["points"]!.AsArray();
            var pts = new List<Vector3>(arr.Count);
            foreach (var p in arr)
            {
                var a = p!.AsArray();
                var v = pl.ToUe([a[0]!.GetValue<double>(), a[1]!.GetValue<double>(), a[2]!.GetValue<double>()]);
                pts.Add(new Vector3((float)v.X, (float)v.Y, (float)v.Z));
            }
            bool closed = line["closed"]?.GetValue<bool>() ?? true;
            if (pts.Count < (closed ? 3 : 2)) continue;
            if (!SweepKerb(s, pts, closed, prof, uM)) continue;
            drawn++; points += pts.Count;
        }
        if (s.Idx.Count == 0) return;
        for (int i = 0; i < s.Nrm.Count; i++) s.Nrm[i] = s.Nrm[i] == Vector3.Zero ? Vector3.UnitZ : Vector3.Normalize(s.Nrm[i]);
        sections.Add(s); mats.Add(matPath(material, "MaterialInstanceConstant")); sectionNames.Add("road:kerbs");
        r["kerbs"] = $"{drawn} kerbs ({points} points, {s.Idx.Count / 3} triangles) in {material}";
    }

    /// The profile swept along one line (UE cm, z up): each face a strip of quads, its vertices its own (hard edges
    /// between faces), the island on the line's inside (its turning side). False when the line has no length.
    static bool SweepKerb(ProcMesh.Section s, List<Vector3> pts, bool closed, double[] prof, float uM)
    {
        int n = pts.Count;
        double area = 0;   // signed, in UE's plan (x, y): its sign says which side of the line is inside
        for (int i = 0; i < n; i++) { var a = pts[i]; var b = pts[(i + 1) % n]; area += a.X * b.Y - b.X * a.Y; }
        // the inward side in plan, per vertex: the mitred normal of the two segments, turned to the island
        var inward = new Vector3[n];
        var u = new float[n];
        float len = 0;
        for (int i = 0; i < n; i++)
        {
            var prev = pts[closed ? (i - 1 + n) % n : Math.Max(i - 1, 0)];
            var next = pts[closed ? (i + 1) % n : Math.Min(i + 1, n - 1)];
            var t = new Vector3(next.X - prev.X, next.Y - prev.Y, 0);
            if (t.LengthSquared() < 1e-6f) t = Vector3.UnitX;
            t = Vector3.Normalize(t);
            var left = new Vector3(-t.Y, t.X, 0);   // left of the direction, in plan
            inward[i] = closed ? (area > 0 ? left : -left) : left;
            if (i > 0) len += Vector3.Distance(pts[i], pts[i - 1]) / 100f;
            u[i] = len / uM;
        }
        if (len <= 0) return false;
        int segs = closed ? n : n - 1;
        float uEnd = closed ? (len + Vector3.Distance(pts[n - 1], pts[0]) / 100f) / uM : u[n - 1];
        for (int f = 0; f < prof.Length; f += 6)
        {
            int b = s.Pos.Count;
            for (int i = 0; i <= segs; i++)
            {
                int k = i % n;
                float ui = closed && i == n ? uEnd : u[k];
                for (int e = 0; e < 2; e++)
                {
                    double across = prof[f + 3 * e], up = prof[f + 3 * e + 1], v = prof[f + 3 * e + 2];
                    s.Pos.Add(pts[k] + inward[k] * (float)(across * 100) + new Vector3(0, 0, (float)(up * 100)));
                    s.Nrm.Add(Vector3.Zero);
                    s.Uv.Add(new Vector2(ui, (float)v));
                }
            }
            for (int i = 0; i < segs; i++)
            {
                // a quad between this vertex's face line and the next one's, facing out of the kerb's solid
                int a0 = b + 2 * i, a1 = a0 + 1, c0 = a0 + 2, c1 = a0 + 3;
                var n0 = ProfileOut(s.Pos[a1] - s.Pos[a0]);
                KerbTri(s, a0, a1, c1, n0); KerbTri(s, a0, c1, c0, n0);
            }
        }
        return true;
    }

    /// The outside of a profile face from its line across (from the road side inward, i.e. the profile's order): that
    /// line turned a right angle in the vertical plane through it, so the road face looks out to the road, the top up
    /// and the inner face into the island.
    static Vector3 ProfileOut(Vector3 across)
    {
        var h = new Vector3(across.X, across.Y, 0);
        float hl = h.Length();
        if (hl < 1e-4f) return Vector3.UnitZ;
        var hin = h / hl;   // inward in plan
        return Vector3.Normalize(hin * -across.Z + new Vector3(0, 0, hl));
    }

    /// A triangle facing n (UE front face: cross(b - a, c - a) against the normal), the normal accumulated.
    static void KerbTri(ProcMesh.Section s, int a, int b, int c, Vector3 n)
    {
        var cr = Vector3.Cross(s.Pos[b] - s.Pos[a], s.Pos[c] - s.Pos[a]);
        if (Vector3.Dot(cr, n) > 0) (b, c) = (c, b);
        s.Nrm[a] += n; s.Nrm[b] += n; s.Nrm[c] += n;
        s.Idx.Add((uint)a); s.Idx.Add((uint)b); s.Idx.Add((uint)c);
    }
}
