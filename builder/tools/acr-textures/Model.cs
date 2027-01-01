using System.Text.Json;
using System.Text.Json.Nodes;
using AcrRef;
using CUE4Parse.FileProvider;
using CUE4Parse.UE4.Assets;
using CUE4Parse.UE4.Assets.Exports;
using CUE4Parse.UE4.Assets.Exports.Material;
using CUE4Parse.UE4.Assets.Exports.StaticMesh;
using CUE4Parse.UE4.Assets.Objects;
using CUE4Parse.UE4.Objects.UObject;

namespace AcrTextures;

/// A static mesh of the game (in GameMesh's frame) with what its materials are, for the app's 3D view: "ACRM", the length of
/// a JSON header (4 bytes), the header, then little-endian arrays, one after the other:
///   position 3 floats, normal 3 floats, uv `uvs` times 2 floats, colour 4 bytes BGRA (when `colour`), for each vertex;
///   then the indices, 4 bytes each; and the same again for each of `lighter`.
/// Header: name, vertices, indices, uvs, colour, sections [{first, count, material}] (material: in `materials`, -1 none), of
/// its LOD0; lighter [{the same, screen}], its next LODs that have fewer triangles in the same materials, `screen` the share
/// of the screen under which the game draws it; picture: that share for the first LOD that is only a picture of the mesh, in
/// a material of its own (0: none); lods; materials [{name, parents, blend, twoSided, clip, textures {parameter:
/// /Game/ package}, scalars, colours, switches}]. A material alone is the same without a vertex.
internal static class Model
{
    public static byte[] Write(IFileProvider game, string package, UStaticMesh mesh)
    {
        var d = GameMesh.Load(game, package);
        var materials = new JsonArray();
        var at = new Dictionary<int, int>();
        foreach (int slot in d.Sections.Select(s => s.MaterialIndex).Distinct())
        {
            var used = slot >= 0 && slot < (mesh.StaticMaterials?.Length ?? 0) ? mesh.StaticMaterials![slot].MaterialInterface : null;
            at[slot] = used is null ? -1 : materials.Count;
            if (used is not null) materials.Add(Describe(() => used.Load() as UMaterialInterface));
        }
        var levels = new List<GameMesh.Data> { d };
        var lighter = new JsonArray();
        float picture = 0;
        var screens = mesh.RenderData?.ScreenSize ?? [];
        for (int lod = d.Lod + 1; lod < Math.Min(d.LodCount, screens.Length); lod++)
        {
            GameMesh.Data l;
            try { l = GameMesh.Load(game, package, lod); }
            catch (Exception) { continue; }   // the mesh is still good without it
            if (l.Lod != lod || l.Idx.Length == 0 || l.Idx.Length > levels[^1].Idx.Length * 3 / 4) continue;
            if (l.Sections.Any(s => !at.ContainsKey(s.MaterialIndex)))
            {
                if (picture == 0 && l.Idx.Length < d.Idx.Length / 20) picture = screens[lod];
                continue;
            }
            var o = Describe(l, at);
            o["screen"] = Number(screens[lod]);
            levels.Add(l);
            lighter.Add(o);
        }
        var header = Describe(d, at);
        header["name"] = d.Name; header["lods"] = GameMesh.LodSummary(mesh); header["lighter"] = lighter; header["picture"] = Number(picture); header["materials"] = materials;
        return File(header, levels);
    }

    public static byte[] Write(UMaterialInterface material) => File(new JsonObject
    {
        ["vertices"] = 0, ["indices"] = 0, ["uvs"] = 1, ["colour"] = false, ["sections"] = new JsonArray(),
        ["name"] = material.Name, ["lods"] = "", ["lighter"] = new JsonArray(), ["picture"] = 0f, ["materials"] = new JsonArray(Describe(() => material)),
    }, []);

    static byte[] File(JsonObject header, IEnumerable<GameMesh.Data> levels)
    {
        using var stream = new MemoryStream();
        using var w = new BinaryWriter(stream);
        var text = JsonSerializer.SerializeToUtf8Bytes(header);
        Array.Resize(ref text, (text.Length + 3) / 4 * 4);   // the arrays start on a multiple of 4
        for (int i = text.Length - 1; i >= 0 && text[i] == 0; i--) text[i] = (byte)' ';
        w.Write("ACRM"u8);
        w.Write(text.Length);
        w.Write(text);
        foreach (var l in levels) Write(w, l);
        w.Flush();
        return stream.ToArray();
    }

    static JsonObject Describe(GameMesh.Data d, Dictionary<int, int> materials) => new()
    {
        ["vertices"] = d.Pos.Length, ["indices"] = d.Idx.Length, ["uvs"] = Math.Clamp(d.UvChannels, 1, 4), ["colour"] = d.Colour is not null,
        ["sections"] = new JsonArray(d.Sections.Select(s => (JsonNode)new JsonObject
        {
            ["first"] = s.FirstIndex, ["count"] = 3 * s.NumTriangles, ["material"] = materials[s.MaterialIndex],
        }).ToArray()),
    };

    static void Write(BinaryWriter w, GameMesh.Data d)
    {
        foreach (var v in d.Pos) { w.Write(v.X); w.Write(v.Y); w.Write(v.Z); }
        foreach (var v in d.Nrm) { w.Write(v.X); w.Write(v.Y); w.Write(v.Z); }
        foreach (var uv in new[] { d.Uv }.Concat(d.UvExtra).Take(Math.Clamp(d.UvChannels, 1, 4)))
            foreach (var t in uv) { w.Write(t.X); w.Write(t.Y); }
        foreach (var c in d.Colour ?? []) w.Write(c);
        foreach (var i in d.Idx) w.Write(i);
    }

    /// The parameters a material is drawn with: an instance's own before its parents', then the base material's defaults.
    static JsonObject Describe(Func<UMaterialInterface?> load)
    {
        JsonObject textures = [], scalars = [], colours = [], switches = [];
        var parents = new JsonArray();
        var o = new JsonObject { ["name"] = "", ["parents"] = parents };
        try
        {
            var top = load() ?? throw new InvalidDataException("no material");
            o["name"] = Package(top);
            for (UMaterialInterface? m = top; m is not null && parents.Count < 16; m = (m as UMaterialInstance)?.Parent?.Load() as UMaterialInterface)
            {
                parents.Add(Package(m));
                if (m is UMaterialInstanceConstant c)
                {
                    foreach (var t in c.TextureParameterValues ?? []) if (Package(t.ParameterValue) is { } p) textures.TryAdd(t.Name, p);
                    foreach (var s in c.ScalarParameterValues ?? []) scalars.TryAdd(s.Name, Number(s.ParameterValue));
                    foreach (var v in c.VectorParameterValues ?? [])
                        if (v.ParameterValue is { } k) colours.TryAdd(v.Name, new JsonArray(Number(k.R), Number(k.G), Number(k.B), Number(k.A)));
                }
                if (m is UMaterialInstance { StaticParameters.StaticSwitchParameters: { } set })
                    foreach (var s in set) switches.TryAdd(s.Name, s.Value);
                if (m.GetOrDefault<FStructFallback>("BasePropertyOverrides") is { } b)
                {
                    if (b.GetOrDefault<bool>("bOverride_TwoSided")) o.TryAdd("twoSided", b.GetOrDefault<bool>("TwoSided"));
                    if (b.GetOrDefault<bool>("bOverride_OpacityMaskClipValue")) o.TryAdd("clip", Number(b.GetOrDefault<float>("OpacityMaskClipValue")));
                }
                if (m is UMaterial u) { o.TryAdd("twoSided", u.TwoSided); o.TryAdd("clip", Number(u.OpacityMaskClipValue)); }
            }
            var all = new CMaterialParams2();
            top.GetParams(all, EMaterialDepth.AllLayers);
            o["blend"] = all.BlendMode.ToString();
            foreach (var (k, t) in all.Textures) if (Package(t) is { } p) textures.TryAdd(k, p);
            foreach (var (k, s) in all.Scalars) scalars.TryAdd(k, Number(s));
            foreach (var (k, v) in all.Colors) colours.TryAdd(k, new JsonArray(Number(v.R), Number(v.G), Number(v.B), Number(v.A)));
            foreach (var (k, v) in all.Switches) switches.TryAdd(k, v);
        }
        catch (Exception e) { o["error"] = $"{e.GetType().Name}: {e.Message}"; }   // the rest of the model is still good
        o["textures"] = textures; o["scalars"] = scalars; o["colours"] = colours; o["switches"] = switches;
        return o;
    }

    static JsonNode Number(float v) => float.IsFinite(v) ? v : 0f;

    static string? Package(object? o)
    {
        var path = o switch
        {
            UObject u => u.GetPathName(), ResolvedObject r => r.GetPathName(), FPackageIndex i => i.ResolvedObject?.GetPathName(), _ => null,
        };
        if (path is null) return null;
        path = path.Split('.')[0];
        int c = path.IndexOf("/Content/", StringComparison.OrdinalIgnoreCase);
        return path.StartsWith("acr/", StringComparison.OrdinalIgnoreCase) && c > 0 ? "/Game/" + path[(c + "/Content/".Length)..] : path;
    }
}
