using System.Numerics;
using CUE4Parse.FileProvider;
using CUE4Parse.UE4.Assets.Exports.StaticMesh;

namespace AcrRef;

/// (fork extension) LOD0 of one of the game's own static meshes, for an IR object template that names it in
/// `acr_render.mesh` (e.g. ACRMapGenerator's procedural guardrails: SM_MetalGuardrailASimpleCenter, drawn with its own
/// MI_MetalGuardrailA and UVs instead of a texture box-projected over a home-made mesh). Read from the player's game at
/// build time, never shipped in the IR.
///
/// Frame: the IR template frame (metres, x along, y up, z across, right-handed, glTF counter-clockwise front faces) from
/// UE's (cm, X, Y, Z up, left-handed): x = X, y = Z, z = Y. That swap mirrors, which turns UE's clockwise front faces
/// into counter-clockwise ones, so the triangle order is kept.
internal static class GameMesh
{
    public sealed record Data(string Name, Vector3[] Pos, Vector2[] Uv, uint[] Idx);

    /// "/Game/Props/X/SM_Y" (or "/Game/Props/X/SM_Y.SM_Y") -> acr/Content/Props/X/SM_Y.uasset
    public static string PackagePath(string gamePath)
    {
        var p = gamePath.Split('.')[0];
        if (!p.StartsWith("/Game/")) throw new ArgumentException($"acr_render.mesh must be a /Game/ path: {gamePath}");
        return "acr/Content/" + p["/Game/".Length..] + ".uasset";
    }

    public static Data Load(IFileProvider p, string gamePath)
    {
        var mesh = p.LoadPackage(PackagePath(gamePath)).GetExports().OfType<UStaticMesh>().FirstOrDefault()
                   ?? throw new InvalidDataException($"no StaticMesh in {gamePath}");
        var lod = mesh.RenderData!.LODs[0];
        var verts = lod.PositionVertexBuffer!.Verts;
        var vb = lod.VertexBuffer!;
        var ib = lod.IndexBuffer!;
        var pos = verts.Select(v => new Vector3(v.X / 100, v.Z / 100, v.Y / 100)).ToArray();
        var uv = Enumerable.Range(0, verts.Length).Select(i => new Vector2(vb.UV[i].UV[0].U, vb.UV[i].UV[0].V)).ToArray();
        var idx = new uint[ib.Length];
        for (int i = 0; i < idx.Length; i++) idx[i] = (uint)ib[i];
        return new Data(mesh.Name, pos, uv, idx);
    }

    /// Wavefront OBJ of the converted mesh (positions, UV0, faces), to look at it.
    public static void WriteObj(Data d, string path)
    {
        using var w = new StreamWriter(path);
        w.WriteLine($"# {d.Name}: IR template frame (x along, y up, z across), metres");
        foreach (var v in d.Pos) w.WriteLine(FormattableString.Invariant($"v {v.X:0.####} {v.Y:0.####} {v.Z:0.####}"));
        foreach (var t in d.Uv) w.WriteLine(FormattableString.Invariant($"vt {t.X:0.#####} {1 - t.Y:0.#####}"));
        for (int i = 0; i + 2 < d.Idx.Length; i += 3)
            w.WriteLine($"f {d.Idx[i] + 1}/{d.Idx[i] + 1} {d.Idx[i + 1] + 1}/{d.Idx[i + 1] + 1} {d.Idx[i + 2] + 1}/{d.Idx[i + 2] + 1}");
    }
}
