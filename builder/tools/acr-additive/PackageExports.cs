using CUE4Parse.UE4.Assets;

namespace AcrAdditive;

/// fork extension: what a package holds, from its export map alone. GetExports() decodes every export: about 50 s for the
/// meshes of one stage's visuals (Verify.CheckVariants).
internal static class PackageExports
{
    /// Whether there is an export of this class in this outer.
    public static bool Has(IPackage pkg, string type, string outer) => pkg is IoPackage io
        ? io.ExportMap.Any(x => io.ResolveObjectIndex(x.ClassIndex)?.Name.Text == type && io.ResolveObjectIndex(x.OuterIndex)?.Name.Text == outer)
        : pkg.GetExports().Any(e => e.ExportType == type && e.Outer?.Name.Text == outer);
}
