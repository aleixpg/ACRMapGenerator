using System.Numerics;
using System.Text.Json.Nodes;
using static AcrRef.Splines;

namespace AcrRef;

/// fork extension (IR stages): a template with `acr_texture` (a BC1 DDS with mips, its path in the Stage IR folder:
/// ACRMapGenerator's concrete blocks) is drawn as its render mesh with the mesh's own UVs (TEXCOORD_0) in that texture. It
/// goes into the section of that texture, as the façades do ("facade:" + texture: Visuals.Facades.cs gives it the texture
/// through a generated MIC); templates that name the same file share it.
internal static partial class VisualObjects
{
    static string? OwnTexture(JsonNode? tpl) => tpl?["acr_texture"] is JsonValue v ? v.GetValue<string>() : null;

    /// Whether a template of the IR's objects has an acr_texture.
    internal static bool HasOwnTexture(JsonNode? objects) => objects?["templates"] is JsonObject t && t.Any(kv => OwnTexture(kv.Value) is not null);

    /// A triangle of a template with an acr_texture goes into that texture's section with its own UVs, one of a template
    /// without is left to the others; null when so, else what is wrong.
    internal static string? OwnTextureSelfTest()
    {
        var objects = JsonNode.Parse("{\"templates\": {\"a\": {\"acr_texture\": \"render/x.dds\"}, \"b\": {}}}")!;
        if (!HasOwnTexture(objects) || HasOwnTexture(JsonNode.Parse("{\"templates\": {\"b\": {}}}"))) return "HasOwnTexture";
        var sec = new Dictionary<string, ProcMesh.Section>();
        var own = new OwnTextures(objects["templates"]!.AsObject(), sec);
        Vector2[] uv = [new(0.1f, 0.2f), new(0.3f, 0.2f), new(0.1f, 0.4f)];
        var mesh = new Mesh([Vector3.Zero, Vector3.UnitX, Vector3.UnitY], [0, 1, 2], Vector3.Zero, Vector3.One, uv, ["m"]);
        V3 Ue(Vector3 v) => new(v.X * 100, v.Z * 100, v.Y * 100);
        if (own.Draw("b", mesh, Matrix4x4.Identity, sec, Ue) || !own.Draw("a", mesh, Matrix4x4.Identity, sec, Ue)) return "which templates are drawn";
        var s = sec[FacadePrefix + "render/x.dds"];
        return sec.Count != 1 || s.Idx.Count != 3 || s.Pos.Count != 3 ? "the section's triangle" : !s.Uv.SequenceEqual(uv) ? "its UVs" : null;
    }

    sealed class OwnTextures
    {
        readonly Dictionary<string, string> _section = new();

        /// The templates with acr_texture; their sections are made here, before the instances are drawn.
        public OwnTextures(JsonObject templates, Dictionary<string, ProcMesh.Section> sec)
        {
            foreach (var (tname, tpl) in templates)
            {
                if (OwnTexture(tpl) is not { } file) continue;
                sec.TryAdd(_section[tname] = FacadePrefix + file, new ProcMesh.Section());
            }
        }

        /// The instance drawn in its texture (true), or not such a template (false: drawn as before).
        public bool Draw(string tname, Mesh mesh, Matrix4x4 m, Dictionary<string, ProcMesh.Section> sec, Func<Vector3, V3> ue)
        {
            if (!_section.TryGetValue(tname, out var key)) return false;
            AddMeshSplit(_ => sec[key], _ => false, mesh, m, ue);
            return true;
        }
    }
}
