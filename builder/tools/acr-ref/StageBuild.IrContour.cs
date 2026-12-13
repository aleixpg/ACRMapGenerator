using System.Text.Json.Nodes;
using static AcrRef.Splines;

namespace AcrRef;

/// fork extension (IR stages): the stage's limit from the IR (stage.json `contour`: one closed line of points, IR
/// frame), used instead of the gates' edges pushed ContourPush out for the ContourSpline and the respawn walls laid
/// along it. ACRMapGenerator writes it where the stage has roundabouts: its own limit joined with each ring and its
/// arms, so a spin on the far side of a ring or a few metres into an arm is not off the stage. Without it (DR2 stages,
/// upstream's IRs, stages without roundabouts) the builder's own contour is kept.
internal static class IrContour
{
    /// The IR's contour in UE cm, or null when it has none; reported in r["ir_contour"].
    public static List<V3>? From(StageBuild.Ir ir, StageBuild.Placement pl, JsonObject r)
    {
        if (IrJson.Key(ir, "contour") is not JsonObject c || c["points"] is not JsonArray pts || pts.Count < 3) return null;
        var line = new List<V3>(pts.Count);
        foreach (var p in pts)
        {
            var a = p!.AsArray();
            line.Add(pl.ToUe([a[0]!.GetValue<double>(), a[1]!.GetValue<double>(), a[2]!.GetValue<double>()]));
        }
        r["ir_contour"] = $"{line.Count} points from stage.json contour ({c["note"]?.GetValue<string>() ?? "no note"})";
        return line;
    }
}
