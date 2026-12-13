using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension (IR stages): stage.json's own keys for the fork's extensions (kerbs, contour), the file parsed once
/// per build however many of them read it (it is several MB with objects), kept until the file changes.
internal static class IrJson
{
    static readonly object Gate = new();
    static (string path, DateTime mtime, JsonNode? root)? _last;

    /// stage.json's top-level `key` in the IR's folder, or null when it has none (or it is null).
    public static JsonNode? Key(StageBuild.Ir ir, string key)
    {
        var path = Path.Combine(ir.Dir, "stage.json");
        if (!File.Exists(path)) return null;
        var mtime = File.GetLastWriteTimeUtc(path);
        lock (Gate)
        {
            if (_last is not { } c || c.path != path || c.mtime != mtime)
                _last = c = (path, mtime, JsonNode.Parse(File.ReadAllText(path)));
            return c.root?[key];
        }
    }
}
