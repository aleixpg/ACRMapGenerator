using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension, IR stages: a road of several surface kinds (a tarmac stage with a gravel stretch) drawn with each
/// kind's own look. stage-build --visuals-road-styles "Gravel=gravel_elatia,Tarmac=tarmac_alsace_dark" (build.ps1 passes
/// the spec's VisualStyles, gen-ir-spec.ps1 -VisualStyles): the road's triangles whose surface code is of a kind with a
/// style other than the stage's (--visuals-style) go to a section of their own, "road:<style>", with that style's
/// [textured.<style>] road material, UV scales and vertex colour. Without the option, or with one kind, the road is one
/// section as before.
internal static class RoadLooks
{
    internal sealed record Styled(string Style, Toml Cfg, ProcMesh.Section Section, string Codes);

    /// "Gravel=gravel_elatia,Tarmac=tarmac_alsace_dark" -> {Gravel: gravel_elatia, Tarmac: tarmac_alsace_dark}.
    public static Dictionary<string, string> Parse(string? spec)
    {
        var d = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        foreach (var part in (spec ?? "").Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            int eq = part.IndexOf('=');
            if (eq <= 0 || eq == part.Length - 1) throw new ArgumentException($"--visuals-road-styles: {part}: expected <kind>=<style>, e.g. Gravel=gravel_hard");
            d[part[..eq].Trim()] = part[(eq + 1)..].Trim().ToLowerInvariant();
        }
        return d;
    }

    /// The surface kind of an ACR physical material, as ACRMapGenerator's surfaces (core/surfaces.py): tarmac, concrete,
    /// cobblestones -> Tarmac; gravel, sand, rock, grass -> Gravel; snow, ice -> Snow; null for the others (walls).
    public static string? KindOf(string? physicalMaterial)
    {
        var m = physicalMaterial ?? "";
        bool Has(params string[] words) => words.Any(w => m.Contains(w, StringComparison.OrdinalIgnoreCase));
        if (Has("Wall")) return null;
        if (Has("Tarmac", "Concrete", "Cobble")) return "Tarmac";
        if (Has("Snow", "Ice")) return "Snow";
        if (Has("Gravel", "Sand", "Rock", "Grass")) return "Gravel";
        return null;
    }

    /// The road split by look: `road` keeps the triangles of the stage's own style (or of no styled kind); each other
    /// style gets a section. triCodes: the surface code of each road triangle, in the order of road.Idx. Empty (road
    /// untouched) when the option is not given, the road is DR2-textured, or every triangle keeps the stage's style.
    public static List<Styled> Split(StageBuild.Ir ir, Visuals.Options opt, ref ProcMesh.Section road, IReadOnlyList<string> triCodes)
    {
        var styles = Parse(opt.RoadStyles);
        if (styles.Count == 0 || !opt.Textured || opt.Dr2On("road") || opt.ConfigPath is null) return [];
        if (triCodes.Count * 3 != road.Idx.Count)
        {
            Console.WriteLine($"visuals: road looks by surface skipped: {triCodes.Count} surface codes for {road.Idx.Count / 3} road triangles");
            return [];
        }
        // surface code -> physical material, from the Stage IR's surfaces
        var pm = new Dictionary<string, string>();
        var stage = JsonNode.Parse(File.ReadAllText(Path.Combine(ir.Dir, "stage.json")));
        foreach (var s in stage?["surfaces"] as JsonArray ?? [])
            if (s?["code"]?.GetValue<string>() is { } code && s["acr_physical_material"]?.GetValue<string>() is { } mat) pm[code] = mat;

        var cfgs = new Dictionary<string, Toml?>();
        Toml? CfgOf(string style)
        {
            if (cfgs.TryGetValue(style, out var known)) return known;
            var c = Toml.Load(opt.ConfigPath);
            if (!c.Overlay("textured", "textured." + style) || !c["textured"].ContainsKey("road"))
            {
                Console.WriteLine($"visuals: road look {style}: no [textured.{style}] road in {opt.ConfigPath}; its stretches keep the stage's look");
                c = null;
            }
            return cfgs[style] = c;
        }

        // each triangle's style: its kind's, unless that is the stage's own (or has no config)
        var styleOf = new string?[triCodes.Count];
        var codesOf = new Dictionary<string, SortedSet<string>>();
        for (int t = 0; t < triCodes.Count; t++)
        {
            var kind = KindOf(pm.GetValueOrDefault(triCodes[t]));
            if (kind is null || !styles.TryGetValue(kind, out var st) || st == opt.Style || CfgOf(st) is null) continue;
            styleOf[t] = st;
            (codesOf.TryGetValue(st, out var set) ? set : codesOf[st] = new SortedSet<string>()).Add(triCodes[t]);
        }
        if (codesOf.Count == 0) return [];

        var src = road;
        var main = New(src);
        var parts = codesOf.Keys.ToDictionary(st => st, _ => New(src));
        var maps = parts.Keys.Append("").ToDictionary(k => k, _ => new Dictionary<uint, uint>());
        for (int t = 0; t < triCodes.Count; t++)
        {
            var key = styleOf[t] ?? "";
            var dst = key.Length == 0 ? main : parts[key];
            var map = maps[key];
            for (int k = 0; k < 3; k++)
            {
                uint v = road.Idx[t * 3 + k];
                if (!map.TryGetValue(v, out var nv))
                {
                    map[v] = nv = (uint)dst.Pos.Count;
                    dst.Pos.Add(road.Pos[(int)v]); dst.Nrm.Add(road.Nrm[(int)v]); dst.Uv.Add(road.Uv[(int)v]);
                    if (road.Tan.Count == road.Pos.Count) dst.Tan.Add(road.Tan[(int)v]);
                }
                dst.Idx.Add(nv);
            }
        }
        road = main;
        var outList = parts.Select(kv => new Styled(kv.Key, cfgs[kv.Key]!, kv.Value, string.Join(", ", codesOf[kv.Key]))).ToList();
        Console.WriteLine($"visuals: road looks by surface: {opt.Style ?? "[textured]"} {main.Idx.Count / 3} triangles; " +
                          string.Join("; ", outList.Select(x => $"{x.Style} {x.Section.Idx.Count / 3} triangles (codes {x.Codes})")));
        return outList;
    }

    static ProcMesh.Section New(ProcMesh.Section like) => new() { Color = like.Color, Collision = like.Collision };
}
