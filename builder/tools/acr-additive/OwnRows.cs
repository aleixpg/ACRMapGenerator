namespace AcrAdditive;

/// fork extension: `strip-rows --legacy <base root> --root /Game/AcrMg [--root ...] [--keep-level <package>...]`
/// Takes the rows of an earlier install of ours out of the tables the registry is about to be built on. A tool that
/// merges every mod's menu tables into its own (AcrLauncher) has ours in it, and the registry would add them twice.
///
/// Ours are the stages whose level is under a content root of ours, less the ones another mod's container has
/// (--keep-level: a stage made with the same tool by someone else). With each go its track, its variants, its place in
/// its location, the location when that leaves it empty, and the image and data layer rows under the root that no
/// remaining row uses. Every other row is written back byte for byte.
internal static class OwnRows
{
    static readonly (string table, string file, string rowStruct)[] Assets =
        [Registry.TexturesTable, Registry.DataLayersTable, .. MenuLocations.All.Select(i => (i.Table, i.File, "DBTexture"))];

    public static int Run(Opts o)
    {
        var legacy = o.Named["legacy"];
        var roots = o.Multi("root").Select(r => r.TrimEnd('/') + "/").ToList();
        if (roots.Count == 0) throw new ArgumentException("strip-rows needs --root");
        var keep = o.Multi("keep-level").ToHashSet(StringComparer.OrdinalIgnoreCase);
        var schema = new Schema(o.Usmap);
        var files = Registry.StageTables.Concat(Assets).ToList();
        var t = files.ToDictionary(x => x.table, x => new DbTable(Registry.TablePath(legacy, x.file), schema, x.rowStruct));
        DbTable levels = t["Levels"], tracks = t["Tracks"], variants = t["TracksVariants"], locations = t["TracksLocations"];

        bool Ours(string package) => roots.Any(r => package.StartsWith(r, StringComparison.OrdinalIgnoreCase));
        // a soft path's package (DbTable.SoftPath): the Value of DBLevel, DBTexture and DBDataLayer
        string Package(DbTable d, DbTable.Row r, int value) =>
            r.Values.FirstOrDefault(v => v.Index == value) is { Zero: false } v ? d.ReadFName(v.Bytes, 0) : "";
        string Ref(DbTable d, DbTable.Row r, int property)
        {
            int p = 0;
            return r.Values.FirstOrDefault(v => v.Index == property) is { Zero: false } v ? d.ReadDbRef(v.Bytes, ref p).row : "";
        }
        HashSet<string> Take(string table, Func<DbTable.Row, bool> gone)
        {
            var keys = t[table].Rows.Where(gone).Select(r => r.Key).ToHashSet();
            t[table].Rows.RemoveAll(r => keys.Contains(r.Key));
            return keys;
        }

        int levelValue = schema.IndexOf("DBLevel", "Value"), asset = schema.IndexOf("DBTrack", "Asset"), track = schema.IndexOf("DBTrackVariant", "Track");
        var goneLevels = Take("Levels", r => Package(levels, r, levelValue) is var p && Ours(p) && !keep.Contains(p));
        // each table is the copy of the mod that wins it, so ours can be in one and not in another: a track or variant
        // named as ours (AcrMg...) whose level or track is not there goes too, and the images and layers in any case
        bool Named(string key) => roots.Any(r => key.StartsWith(r.TrimEnd('/')[(r.TrimEnd('/').LastIndexOf('/') + 1)..], StringComparison.OrdinalIgnoreCase));
        var goneTracks = Take("Tracks", r => Ref(tracks, r, asset) is var x && (goneLevels.Contains(x) || Named(r.Key) && !levels.Has(x)));
        var goneVariants = Take("TracksVariants", r => Ref(variants, r, track) is var x && (goneTracks.Contains(x) || Named(r.Key) && !tracks.Has(x)));

        int list = schema.IndexOf("DBTrackLocation", "Tracks"), first = schema.IndexOf("DBTrackLocation", "DefaultVariant");
        var changed = new HashSet<string>();
        if (goneLevels.Count > 0) changed.Add("Levels");
        if (goneTracks.Count > 0) changed.Add("Tracks");
        if (goneVariants.Count > 0) changed.Add("TracksVariants");
        var goneLocations = new HashSet<string>();
        foreach (var l in locations.Rows)
        {
            if (l.Values.FirstOrDefault(v => v.Index == list) is not { Zero: false } v) continue;
            var had = locations.ReadDbRefs(v.Bytes, true);
            var left = had.Where(x => !goneTracks.Contains(x.row) && (tracks.Has(x.row) || !Named(x.row))).ToList();
            if (left.Count == had.Count) continue;
            changed.Add("TracksLocations");
            if (left.Count == 0) { goneLocations.Add(l.Key); continue; }
            l.Set(list, locations.DbRefs(left, true));
            // another mod's stages are in a location of ours: it opens on one that is still there
            if (goneVariants.Contains(Ref(locations, l, first))
                && variants.Rows.FirstOrDefault(x => left.Any(k => k.row == Ref(variants, x, track))) is { } other)
                l.Set(first, locations.DbRef("TracksVariants", other.Key));
        }
        Take("TracksLocations", r => goneLocations.Contains(r.Key));

        // the images and data layers of ours that nothing left refers to
        var used = new HashSet<(string, string)>();
        foreach (var (table, _, rowStruct) in Registry.StageTables)
            foreach (var r in t[table].Rows) used.UnionWith(schema.References(t[table], r, rowStruct));
        var lines = new List<string>();
        foreach (var (table, _, rowStruct) in Assets)
        {
            int value = schema.IndexOf(rowStruct, "Value");
            var gone = Take(table, r => Ours(Package(t[table], r, value)) && !used.Contains((table, r.Key)));
            if (gone.Count > 0) { changed.Add(table); lines.Add($"{gone.Count} {table}"); }
        }

        if (changed.Count == 0)
        {
            Console.WriteLine("no stages of an earlier install of ours in the base tables");
            return 0;
        }
        foreach (var (table, file, _) in files.Where(x => changed.Contains(x.table))) t[table].Save(Registry.TablePath(legacy, file));
        Console.WriteLine($"took the rows of an earlier install of ours out of the base tables: {goneLevels.Count} stage(s) {string.Join(", ", goneLevels)}");
        Console.WriteLine($"  rows: {goneTracks.Count} Tracks, {goneVariants.Count} TracksVariants, {goneLocations.Count} TracksLocations{string.Concat(lines.Select(x => ", " + x))}");
        return 0;
    }
}

internal sealed partial class Schema
{
    /// Every row a row refers to (FDBReference), at any depth of its properties: SkipStruct calls _struct at each struct.
    public List<(string table, string row)> References(DbTable t, DbTable.Row r, string rowStruct)
    {
        var res = new List<(string, string)>();
        _struct = (d, p, type) => { if (type == "DBReference") res.Add(t.ReadDbRef(d, ref p)); };
        try
        {
            foreach (var v in r.Values.Where(v => !v.Zero)) { int p = 0; SkipProperty(v.Bytes, ref p, Property(rowStruct, v.Index), t.Package); }
        }
        finally { _struct = null; }
        return res;
    }
    Action<byte[], int, string>? _struct;
}
