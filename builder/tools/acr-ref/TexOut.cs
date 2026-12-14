using CUE4Parse.UE4.Assets.Exports.Texture;

namespace AcrRef;

/// fork extension, read-only: `acr-ref tex-out <package path or texture name>... --out <dir>`: each texture's biggest mip
/// up to 1024 px, decoded, as <name>.<width>x<height>.rgba (8 bits a channel, rows from the top). Input of
/// scripts/ground_blend_preview.py. They are the game's files: for the own machine only, never in the repository.
internal static class TexOut
{
    const int MaxSize = 1024;

    public static int Run(Options o)
    {
        if (o.Out is null || o.Positional.Count == 0) throw new ArgumentException("tex-out <texture>... --out <dir>");
        Directory.CreateDirectory(o.Out);
        using var p = Program.Open(o);
        int failed = 0;
        foreach (var name in o.Positional.Select(x => x.Split('/')[^1]))
        {
            var key = p.Files.Keys.FirstOrDefault(k => k.EndsWith($"/{name}.uasset", StringComparison.OrdinalIgnoreCase));
            var pd = key is null ? null : p.LoadPackage(key).GetExports().OfType<UTexture2D>().FirstOrDefault()?.PlatformData;
            var fmt = pd?.PixelFormat.ToString() switch { "PF_DXT1" => Dds.Fmt.BC1, "PF_DXT5" => Dds.Fmt.BC3, "PF_BC5" => Dds.Fmt.BC5, _ => (Dds.Fmt?)null };
            var mip = pd?.Mips.FirstOrDefault(m => m.SizeX <= MaxSize && m.BulkData?.Data is { Length: > 0 });
            if (fmt is null || mip is null)
            {
                Console.Error.WriteLine($"{name}: {(key is null ? "not in the game files" : "no BC1, BC3 or BC5 mip to decode")}");
                failed++;
                continue;
            }
            var file = Path.Combine(o.Out, $"{name}.{mip.SizeX}x{mip.SizeY}.rgba");
            File.WriteAllBytes(file, Dds.DecodeBlocks(fmt.Value, mip.BulkData!.Data!, mip.SizeX, mip.SizeY));
            Console.WriteLine($"{key} -> {file}");
        }
        return failed == 0 ? 0 : 1;
    }
}
