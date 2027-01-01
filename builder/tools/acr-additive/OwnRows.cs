namespace AcrAdditive;

/// fork extension: a mod manager merges every mod's menu tables into one of its own, our stages' rows with them. That
/// table is then the base of our next registry, so our rows are taken out of it first and written again from the specs.
internal static class OwnRows
{
    /// `own-rows --legacy <base root> --vanilla <legacy root> [--others <file>] <stage spec dir|json>...`: takes out of the base's tables, in place,
    /// the rows of the specs' stages and, with --others (the level packages other mods' containers have, one a line), of
    /// stages under the specs' roots that no container has any more. A row of the same name with another level is another
    /// mod's stage: it stays, and `registry` stops at it.
    public static int Run(Opts o)
    {
        var legacy = o.Named["legacy"];
        var specs = o.Positional.SelectMany(p => Directory.Exists(p) ? Directory.GetFiles(p, "*.json") : [p]).Select(p => StageSpec.Load(p)).ToList();
        if (specs.Count == 0) throw new ArgumentException("no stage specs");
        var others = o.Named.TryGetValue("others", out var f) ? File.ReadAllLines(f).ToHashSet(StringComparer.OrdinalIgnoreCase) : null;
        var schema = new Schema(o.Usmap);
        DbTable Open(string file, string rowStruct) => new(Registry.TablePath(legacy, file), schema, rowStruct);
        var levels = Open("Common/DT_Levels", "DBLevel");
        var tracks = Open("TrackSelection/DT_Tracks", "DBTrack");
        var variants = Open("TrackSelection/DT_TracksVariants", "DBTrackVariant");
        var locations = Open("TrackSelection/DT_TracksLocations", "DBTrackLocation");
        var textures = Open(Registry.TexturesTable.file, Registry.TexturesTable.rowStruct);
        var layers = Open(Registry.DataLayersTable.file, Registry.DataLayersTable.rowStruct);
        var images = MenuLocations.All.Select(i => Open(i.File, "DBTexture")).ToList();
        var plates = Open(MenuLocations.Round.File, MenuLocations.PlateStruct);

        var roots = specs.Select(s => s.Root).Distinct().ToList();
        bool Ours(string package) => roots.Any(r => package.StartsWith(r + "/", StringComparison.OrdinalIgnoreCase));
        int level = schema.IndexOf("DBLevel", "Value"), texture = schema.IndexOf("DBTexture", "Value"), layer = schema.IndexOf("DBDataLayer", "Value");

        // the stages: the specs' own, but for a name that is another level's there, and those left without their files
        var gone = specs.Select(s => s.Id).ToHashSet();
        foreach (var r in levels.Rows)
        {
            if (Package(levels, r, level) is not { } package) continue;
            if (specs.FirstOrDefault(s => s.Id == r.Key) is { } spec)
            {
                if (!package.Equals(spec.Level, StringComparison.OrdinalIgnoreCase)) gone.Remove(r.Key);
            }
            else if (others is not null && Ours(package) && !others.Contains(package)) gone.Add(r.Key);
        }
        var listed = levels.Rows.Concat(tracks.Rows).Select(r => r.Key).Where(gone.Contains).Distinct().ToList();

        bool OfGone(DbTable t, DbTable.Row r, int index) => Package(t, r, index) is { } p && Ours(p) && p.Split('/').Any(gone.Contains);
        int track = schema.IndexOf("DBTrackVariant", "Track");
        var goneVariants = variants.Rows.Where(r => Ref(variants, r, track) is { } t && gone.Contains(t)).Select(r => r.Key).ToHashSet();
        int n = levels.Rows.RemoveAll(r => gone.Contains(r.Key)) + tracks.Rows.RemoveAll(r => gone.Contains(r.Key))
                + variants.Rows.RemoveAll(r => goneVariants.Contains(r.Key))
                + textures.Rows.RemoveAll(r => OfGone(textures, r, texture)) + layers.Rows.RemoveAll(r => OfGone(layers, r, layer));

        // the locations: without those stages. One of the specs' is made again, with the other mods' stages in it
        // (Registry.OtherTracks), and one with no stage left is not needed: their rows and images go too
        var remade = specs.Where(s => s.Location.Template is not null).Select(s => s.Location.Row).ToHashSet();
        remade.ExceptWith(new DbTable(Registry.TablePath(o.Named["vanilla"], "TrackSelection/DT_TracksLocations"), schema, "DBTrackLocation").Rows.Select(r => r.Key));
        int list = schema.IndexOf("DBTrackLocation", "Tracks"), first = schema.IndexOf("DBTrackLocation", "DefaultVariant");
        int own = schema.IndexOf("DBTrack", "Variants");
        foreach (var l in locations.Rows.ToList())
        {
            if (l.Values.FirstOrDefault(v => v.Index == list) is not { Zero: false } v) continue;
            var had = locations.ReadDbRefs(v.Bytes, true);
            var left = had.Where(x => !gone.Contains(x.row)).ToList();
            if (left.Count == had.Count) continue;
            n++;
            if (left.Count == 0 || remade.Contains(l.Key)) { locations.Rows.Remove(l); continue; }
            l.Set(list, locations.DbRefs(left, true));
            if (Ref(locations, l, first) is { } d && goneVariants.Contains(d)
                && tracks.Rows.FirstOrDefault(r => r.Key == left[0].row)?.Values.FirstOrDefault(x => x.Index == own) is { Zero: false } its
                && tracks.ReadDbRefs(its.Bytes, true) is { Count: > 0 } of)
                l.Set(first, locations.DbRef("TracksVariants", of[0].row));
        }
        bool OfNoLocation(DbTable t, DbTable.Row r, int index) =>
            Package(t, r, index) is { } p && roots.FirstOrDefault(x => p.StartsWith($"{x}/Locations/", StringComparison.OrdinalIgnoreCase)) is { } root
            && !locations.Has(p[$"{root}/Locations/".Length..].Split('/')[0]);
        foreach (var t in images) n += t.Rows.RemoveAll(r => OfNoLocation(t, r, texture));
        var plate = MenuLocations.Plates.Select(i => schema.IndexOf(MenuLocations.PlateStruct, i.Field)).ToList();
        n += plates.Rows.RemoveAll(r => plate.Any(i => OfNoLocation(plates, r, i)));

        if (n == 0) return 0;
        foreach (var (t, file) in new[] { (levels, "Common/DT_Levels"), (tracks, "TrackSelection/DT_Tracks"), (variants, "TrackSelection/DT_TracksVariants"),
                     (locations, "TrackSelection/DT_TracksLocations"), (textures, Registry.TexturesTable.file), (layers, Registry.DataLayersTable.file),
                     (plates, MenuLocations.Round.File) }
                     .Concat(images.Zip(MenuLocations.All, (t, i) => (t, i.File))))
            t.Save(Registry.TablePath(legacy, file));
        var stale = listed.Where(id => specs.All(s => s.Id != id)).ToList();
        Console.WriteLine($"another mod's tables list stages of ours: {n} rows left out, {listed.Count - stale.Count} stages written again"
                          + (stale.Count > 0 ? $", {stale.Count} no longer installed: {string.Join(", ", stale)}" : ""));
        return 0;
    }

    static string? Package(DbTable t, DbTable.Row r, int index) =>
        r.Values.FirstOrDefault(v => v.Index == index) is { Zero: false } v ? t.ReadFName(v.Bytes, 0) : null;

    static string? Ref(DbTable t, DbTable.Row r, int index)
    {
        int p = 0;
        return r.Values.FirstOrDefault(v => v.Index == index) is { Zero: false } v ? t.ReadDbRef(v.Bytes, ref p).row : null;
    }
}
