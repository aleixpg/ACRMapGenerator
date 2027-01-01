using System.Buffers.Binary;
using System.Text;
using System.Text.Json.Nodes;
using CUE4Parse.MappingsProvider;
using static AcrRef.Splines;

namespace AcrRef;

/// (fork extension) A stage's variants (stage.json `variants`, docs/ir-stages.md "Variants"): a shorter one, the other
/// direction, listed together under one track as the game's own are. They share the level, and with it the collision,
/// the sky and everything drawn; each has its own gameplay cell (road splines, start, sectors, finish, stop, respawn
/// walls, gantries, its own objects: stage.json drive_objects, its own rally day items) and its own pacenotes.
///
/// How the game picks one: the variant's row names the data layers to load (DT_TracksVariants DataLayers), and a World
/// Partition cell loads while one of its layers is active. Each way to drive has two data layers of its own, as each of
/// the game's variants has (DataLayers.cs; the spec's OwnLayers, one of them with its Drive): its GameplayActors layer
/// holds its gameplay cell and its marshals' cells, its RallyProps layer is empty for now. A gameplay cell is one of
/// Hafren's cells under that cell's name, made from the forward gameplay cell as the only one of a stage without variants
/// is: first the four that are not spatially loaded (SlotCells), then cells of Hafren's grid taken off it as the
/// marshals' are (Unspatial). The rest of Hafren's cells get one of its own layers, which no row loads now (HiddenLayer).
///
/// What is drawn is in that gameplay cell for a stage without variants. Here it would be needed in each, hundreds of MB
/// a time, so it goes to a level of its own, always loaded (SharedLevel; as the marshals' and the service park's are),
/// owned by a plain actor (GameMeshInstances.StageActor) instead of the gameplay actors, which are taken out of it.
///
/// The marshals (Marshals.BuildDrives): each variant's at its own start and stop, in two more cells loaded with its layer
/// alone. Hafren's other cells are loaded by distance to their square of its grid, and a longer stage lies mostly outside
/// that grid: the ones taken are made like the gameplay cells, not spatially loaded, in the grid's top level (Unspatial).
///
/// The collision is shared but for each drive's own solid objects (a canopy tent, a parked ambulance): their colliders
/// are keyed by that drive's GameplayActors layer in the BakedData (Variants.Colliders.cs), as the game keys its own rally
/// props' by their layer.
internal static partial class Variants
{
    const string World = "WalesS4HafrenSouth", HostCell = "22VG0QIP9ATUQI633K86KWPFP";
    const string Table = "DT_PacenoteHafrenSouthForward", TablePackage = "/Game/Data/Pacenote/Tables/" + Table;
    const string SharedName = "StageVisuals";
    public const string SharedLevel = $@"acr\Content\Levels\{World}\{SharedName}";
    /// Hafren's reverse RallyProps layer: every row loads the stage's own layers, so this one hides Hafren's cells.
    const string HiddenLayer = "DataLayer_C2CDF8EA4FD154BD45E63F93ACB7BD69";

    /// Hafren's cells not spatially loaded, each with one of its four layers alone (forward and reverse gameplay, forward
    /// and reverse rally props): the first places for gameplay cells, in this order.
    static readonly string[] SlotCells = [HostCell, "7FF9A0XR2HIRJVFZU6AEAFHMU", "1LS8FPM8JIMX697U3QIPKC01K", "BGX49LHZC23L8K2N5YQKY2TIG"];

    /// One way to drive the stage: the first is the full stage (its Ir the main one), the rest its variants.
    internal sealed class Drive(StageBuild.Ir ir, string name, int index)
    {
        public readonly StageBuild.Ir Ir = ir;
        public readonly string Name = name;
        public bool Full => index == 0;
        /// Its gameplay cell (one of Hafren's names) and its own GameplayActors layer's instance: Assign, or Restore.
        public string CellName { get; private set; } = "";
        public string Layer { get; private set; } = "";
        /// Whether its cell is one of Hafren's grid, taken off it (Stream).
        public bool OffGrid => index >= SlotCells.Length;
        internal void Set(string cell, string layer) => (CellName, Layer) = (cell, layer);
        /// Its gameplay cell and pacenote table under a legacy root.
        public string Cell => $@"acr\Content\Levels\{World}\_Generated_\{CellName}";
        public string Pacenote => Full ? HostPaths.Pacenote : $@"acr\Content\Levels\{World}\{TableName}";
        string TableName => Full ? Table : "DT_Pacenote_" + Name;

        /// Its start and finish gantries, taken while the visuals were built (Visuals.AddDriveGates), written into its
        /// cell; null if the placer refused them (GatesReport says why).
        public GameMeshInstances? Gates;
        public JsonObject? GatesReport;
        /// Its own objects (Ir.DriveObjects: its own rally day items, the signs, points, vehicles and course), taken
        /// while the visuals were built (Visuals.AddDriveObjects) with the ground under them laid, written into its cell;
        /// null: it has none.
        /// ObjectsReport: how many were listed and placed, and why the others were not.
        public GameMeshInstances? Objects;
        public JsonObject? ObjectsReport;
        /// Its own solid objects placed (not knock_over: by reference in its cell), by id; and the collider shapes of all
        /// its own solid ones by id (ObjectColliders' rules, taken with the BakedData; null: colliders off or no
        /// --objects). Those placed get theirs keyed by its layer (Variants.Colliders.cs).
        public readonly List<string> Solid = [];
        public Dictionary<string, List<ObjectColliders.Shape>>? Shapes;
        /// Its road as its gameplay cell has it (StageBuild.BuildCell), for its marshals.
        public StageBuild.CellInfo? Info;
        public RoadCorridor? Road;
        /// Hafren's cells that hold its marshals (Marshals.BuildDrives), each with the box they stand in (UE cm).
        public readonly Dictionary<string, (V3 lo, V3 hi)> MarshalCells = [];

        /// The pacenote table's package and object under this variant's name (below the level's folder: relocated with it).
        public void NameTable(LegacyPackage pkg)
        {
            if (Full) return;
            string to = $"/Game/Levels/{World}/{TableName}";
            Rename(pkg, TablePackage, to);
            Rename(pkg, Table, TableName);
            pkg.SetPackageName(to);
        }

        /// The host gameplay cell as this variant's: its pacenote table, its gantries, the cell's own name.
        public void Finish(LegacyPackage cell, string usmap, JsonObject report)
        {
            if (Gates is { Count: > 0 })
            {
                var rep = GatesReport!["by_reference"]!.DeepClone().AsObject();
                foreach (var (k, v) in Gates.Write(cell, ReplayCameras.Mappings(usmap))) rep[k] = v?.DeepClone();
                report["gantries"] = rep;
            }
            // refused (Visuals.AddDriveGates): no gantries of its own, the reason kept for the report and stage-check
            else if (GatesReport?["by_reference"]?["gates"] is JsonObject refused)
                report["gantries_not_placed"] = refused.DeepClone();
            foreach (var (id, g) in GatesReport?["by_reference"]?["gates"] as JsonObject ?? [])
                Console.WriteLine($"  {id}: {g?["placed"]}");
            // its own objects: the actors the car knocks over, and the ground tiles under them laid while the visuals were
            // built; the solid ones by reference (their colliders are in the BakedData, Variants.Colliders.cs)
            // none taken while its IR lists some: no report, which stage-check fails (a stage with variants is always built
            // with its visuals; objects off writes its own report, Visuals.DriveObjectsOff)
            if (ObjectsReport is not null)
            {
                var rep = ObjectsReport.DeepClone().AsObject();
                if (Objects?.WriteKnockOver(cell, ReplayCameras.Mappings(usmap), null) is { } knocked) rep["knock_over"] = knocked;
                if (Objects is { Count: > 0 } solid)
                {
                    var byRef = solid.Write(cell, ReplayCameras.Mappings(usmap));
                    if (rep["service_park_pad"] is { } pad) byRef["service_park_pad"] = pad.DeepClone();   // GameMeshInstances.Check settles them on it
                    rep["by_reference"] = byRef;
                }
                report["drive_objects"] = rep;
                if (rep["off"] is { } off) Console.WriteLine($"  its own rally day items: {rep["listed"]}, not built: {off}");
                else Console.WriteLine($"  its own rally day items: {rep["placed"]} of {rep["listed"]} placed ({rep["solid"]} solid, by reference)" + (rep["not_placed"] is JsonObject { Count: > 0 } np ? $", {np.Count} not: {string.Join("; ", np.Take(3).Select(kv => $"{kv.Key} {kv.Value}"))}" : ""));
            }
            if (Full) return;
            Rename(cell, TablePackage, $"/Game/Levels/{World}/{TableName}");
            Rename(cell, Table, TableName);
            RenameCell(cell, HostCell, CellName);
        }
    }

    /// A copy of one of Hafren's cells as another of them: its names, its package and the level's runtime cell.
    internal static void RenameCell(LegacyPackage cell, string fromCell, string toCell)
    {
        if (fromCell.Length != toCell.Length) throw new ArgumentException($"cell names {fromCell} and {toCell} differ in length");
        if (fromCell == toCell) throw new ArgumentException($"cell {fromCell} renamed to itself");
        var names = cell.Names.ToList();
        int renamed = 0;
        for (int i = 0; i < names.Count; i++)
            if (names[i].Contains(fromCell)) { cell.RenameName(i, names[i].Replace(fromCell, toCell)); renamed++; }
        cell.SetPackageName($"/Game/Levels/{World}/_Generated_/{toCell}");
        // the level's WorldPartitionRuntimeCell: a string in its data, the names equally long
        byte[] from = Encoding.ASCII.GetBytes(fromCell), to = Encoding.ASCII.GetBytes(toCell);
        int level = Marshals.Level(cell), paths = 0;
        var d = (byte[])cell.GetExportData(level).Clone();
        for (int at = d.AsSpan().IndexOf(from); at >= 0; at = d.AsSpan().IndexOf(from)) { to.CopyTo(d, at); paths++; }
        if (renamed == 0 || paths != 1) throw new InvalidDataException($"the cell {fromCell} names itself {renamed} times and its runtime cell {paths} times (expected 1 or more, and 1)");
        cell.SetExportData(level, d);
    }

    static void Rename(LegacyPackage pkg, string from, string to)
    {
        int i = pkg.FindName(from);
        if (i < 0) throw new InvalidDataException($"{pkg.PackageName}: no name {from}");
        pkg.RenameName(i, to);
    }

    /// The full stage and its variants; null: a stage without variants, built as ever.
    public static List<Drive>? Load(StageBuild.Ir main)
    {
        if (main.Json["variants"] is not JsonArray { Count: > 0 } listed)
            return main.DriveObjects is null ? null : throw new InvalidDataException($"{main.Id}: drive_objects without variants (a stage without them has all its objects in objects.instances)");
        var all = new List<Drive> { new(main, "full", 0) };
        foreach (var v in listed)
        {
            string name = v!["name"]!.GetValue<string>();
            if (name.Length == 0 || !name.All(c => char.IsAsciiLetterOrDigit(c) || c == '_') || all.Any(d => d.Name == name)) throw new InvalidDataException($"variant name '{name}'");
            all.Add(new(StageBuild.Ir.LoadVariant(main, Path.Combine(main.Dir, v["file"]!.GetValue<string>())), name, all.Count));
        }
        CheckDriveObjects(main, all);
        return all;
    }

    /// Each drive's own objects (stage.json drive_objects): every id once among the shared instances and all the
    /// drives', every template one of the main's objects.templates, and a transform to place it by.
    static void CheckDriveObjects(StageBuild.Ir main, List<Drive> drives)
    {
        var templates = main.Objects["templates"] as JsonObject ?? [];
        var seen = (main.Objects["instances"] as JsonArray ?? []).Select(i => i?["id"]?.GetValue<string>()).OfType<string>().ToHashSet();
        foreach (var d in drives)
            foreach (var inst in d.Ir.DriveObjects ?? [])
            {
                string id = inst?["id"]?.GetValue<string>() ?? throw new InvalidDataException($"variant {d.Name}: a drive_objects instance without an id");
                if (!seen.Add(id)) throw new InvalidDataException($"variant {d.Name}: drive_objects id {id} is already used (shared or another drive's)");
                string t = inst["template"]?.GetValue<string>() ?? "";
                if (!templates.ContainsKey(t)) throw new InvalidDataException($"variant {d.Name}: drive_objects {id} names template '{t}', which the main stage.json's objects.templates has not");
                if (inst["transform"] is not JsonObject) throw new InvalidDataException($"variant {d.Name}: drive_objects {id} has no transform");
            }
    }

    /// Each drive's gameplay cell and its own layer (own: the spec's OwnLayers, one with each drive's name): written into
    /// the report, from where stage-check reads them (Restore). The cells past SlotCells are the grid's last ones; the
    /// marshals take theirs from the front (MarshalCells).
    public static JsonObject Assign(List<Drive> drives, string legacy, IReadOnlyList<DataLayers.Own>? own)
    {
        if (own is null) throw new ArgumentException("a stage with variants needs --own-layers: two data layers for each of them");
        var grid = SpareCells(legacy);
        var layout = new JsonObject();
        for (int i = 0; i < drives.Count; i++)
        {
            var d = drives[i];
            var layer = own.Where(l => l.Drive == d.Name).ToList();
            if (layer.Count != 1) throw new InvalidDataException($"variants: {layer.Count} own layers for {d.Name} (the spec's OwnLayers: write it again, scripts\\gen-ir-spec.ps1)");
            int g = i - SlotCells.Length;
            if (g >= grid.Count / 2) throw new InvalidDataException($"variants: {drives.Count - 1} besides the full stage, more than Hafren's grid has cells for");
            d.Set(d.OffGrid ? grid[grid.Count - 1 - g] : SlotCells[i], layer[0].Instance);
            layout[d.Name] = new JsonObject { ["cell"] = d.CellName, ["layer"] = d.Layer };
        }
        if (own.FirstOrDefault(l => l.Drive is { } n && drives.All(d => d.Name != n)) is { } stray) throw new InvalidDataException($"variants: own layer {stray.Asset} for {stray.Drive}, which is none of them");
        return layout;
    }

    /// The drives' cells and layers as stage-build had them (its report's variant_layout).
    public static void Restore(List<Drive> drives, JsonNode? layout)
    {
        foreach (var d in drives)
        {
            var x = layout?[d.Name] ?? throw new InvalidDataException($"variants: the report has no cell for {d.Name}");
            d.Set(x["cell"]!.GetValue<string>(), x["layer"]!.GetValue<string>());
        }
    }

    /// The cells of a drive's own GameplayActors layer: its gameplay cell and its marshals'. Without variants the full
    /// stage's is the forward gameplay cell.
    internal static IReadOnlyList<string> CellsOf(List<Drive>? drives, string name)
    {
        if (drives is null) return name == "full" ? [HostCell] : throw new InvalidDataException($"own layer for {name}: the stage has no variants");
        var d = drives.SingleOrDefault(x => x.Name == name) ?? throw new InvalidDataException($"own layer for {name}, none of the variants");
        return [d.CellName, .. d.MarshalCells.Keys];
    }

    /// The grid's cells the marshals can have: the spare ones the drives have not taken.
    internal static List<string> MarshalCells(string legacy, List<Drive> drives) =>
        [.. SpareCells(legacy).Except(drives.Select(d => d.CellName))];

    /// config/scenery.toml's cells for these variants: each one's gameplay cell loads, and its marshals' cells with its layer
    /// alone (marshals: cell -> layer, as the report has them; default: the drives' MarshalCells); no other cell does.
    public static Scenery.Plan Cells(Scenery.Plan plan, List<Drive> drives, Dictionary<string, string>? marshals = null) =>
        plan with
        {
            KeepCells = [.. drives.Select(d => d.CellName)], ReverseLayers = [HiddenLayer], HiddenLayer = HiddenLayer,
            SetLayers = marshals ?? drives.SelectMany(d => d.MarshalCells.Keys.Select(c => (c, d.Layer))).ToDictionary(x => x.c, x => x.Layer),
        };

    // ---------------- the marshals' cells ----------------

    const string CellDataClass = "WorldPartitionRuntimeCellDataSpatialHash", HashClass = "WorldPartitionRuntimeSpatialHash";

    /// Hafren's cells loaded by distance, by name: none is loaded in a stage with variants, so the drives and the marshals
    /// can have them. The marshal groups' own host cells are left out: each group's copy is renamed from its host cell to
    /// the one it takes, which has to be another.
    internal static List<string> SpareCells(string legacy)
    {
        var pkg = new LegacyPackage(HostPaths.Resolve(legacy, Scenery.Persistent));
        return [.. Enumerable.Range(0, pkg.ExportCount).Where(e => pkg.ExportClass(e) == Scenery.CellExportClass && Scenery.SpatiallyLoaded(pkg.GetExportData(e)))
            .Select(pkg.ExportName).Except(Marshals.HostCells).Order(StringComparer.Ordinal)];
    }

    /// The grid's lists of cells in the runtime hash's data: where each starts (its count) and its cells (exports). A list is
    /// a count and as many references to cells; every cell of the level has to be in exactly one.
    static (int hash, List<(int at, List<int> cells)> lists) CellLists(LegacyPackage pkg)
    {
        int hash = Enumerable.Range(0, pkg.ExportCount).Single(e => pkg.ExportClass(e) == HashClass);
        var cells = Enumerable.Range(0, pkg.ExportCount).Where(e => pkg.ExportClass(e) == Scenery.CellExportClass).ToHashSet();
        var d = pkg.GetExportData(hash);
        int I(int at) => at + 4 <= d.Length ? BinaryPrimitives.ReadInt32LittleEndian(d.AsSpan(at)) : -1;
        var lists = new List<(int, List<int>)>();
        for (int p = 0; p + 8 <= d.Length; p++)
        {
            int n = I(p);
            if (n < 1 || n > cells.Count || !cells.Contains(I(p + 4) - 1)) continue;
            var l = Enumerable.Range(1, n).Select(k => I(p + 4 * k) - 1).ToList();
            if (!l.All(cells.Contains)) continue;
            lists.Add((p, l));
            p += 4 * n + 3;
        }
        var all = lists.SelectMany(l => l.Item2).ToList();
        if (all.Count != cells.Count || !cells.SetEquals(all)) throw new InvalidDataException($"the grid lists {all.Count} cells, {all.Distinct().Count()} of the level's {cells.Count}");
        return (hash, lists);
    }

    /// Whether the cell is loaded by its data layers alone: not spatially loaded, in the same list as the gameplay cells.
    internal static bool IsUnspatial(LegacyPackage pkg, string cell)
    {
        int c = pkg.FindExport(cell, Scenery.CellExportClass), host = pkg.FindExport(HostCell, Scenery.CellExportClass);
        return !Scenery.SpatiallyLoaded(pkg.GetExportData(c)) && CellLists(pkg).lists.Any(l => l.cells.Contains(c) && l.cells.Contains(host));
    }

    /// The cell as the gameplay cells are: not spatially loaded, its data theirs (the grid's top level) but for the bounds
    /// of what it holds (UE cm), and moved from its square's list to theirs.
    static void Unspatial(LegacyPackage pkg, string cell, V3 lo, V3 hi)
    {
        int c = pkg.FindExport(cell, Scenery.CellExportClass), host = pkg.FindExport(HostCell, Scenery.CellExportClass);
        pkg.SetExportData(c, Scenery.NotSpatial(pkg.GetExportData(c)));
        pkg.SetExportData(CellDataOf(pkg, cell), (byte[])pkg.GetExportData(CellDataOf(pkg, HostCell)).Clone());
        SetContentBounds(pkg, cell, lo, hi);
        var (hash, lists) = CellLists(pkg);
        var from = lists.Single(l => l.cells.Contains(c));
        var to = lists.Single(l => l.cells.Contains(host));
        if (from.at == to.at) return;
        var d = pkg.GetExportData(hash).ToList();
        byte[] Int(int v) => BitConverter.GetBytes(v);
        void Out() { d.RemoveRange(from.at + 4 + 4 * from.cells.IndexOf(c), 4); Set(from.at, from.cells.Count - 1); }
        void In() { d.InsertRange(to.at + 4 + 4 * to.cells.Count, Int(c + 1)); Set(to.at, to.cells.Count + 1); }
        void Set(int at, int v) { var b = Int(v); for (int k = 0; k < 4; k++) d[at + k] = b[k]; }
        if (from.at > to.at) { Out(); In(); } else { In(); Out(); }   // the later one first: the other's place holds
        pkg.SetExportData(hash, [.. d]);
    }

    /// Where the values of a cell's data start, by slot: Position (0, a vector), Extent (1, a float), ContentBounds (2, a box:
    /// two vectors and IsValid), GridName (4), Priority (5), HierarchicalLevel (6); CellBounds (3) the game's have not.
    static Dictionary<int, int> CellData(byte[] d)
    {
        int p = 0;
        var at = new Dictionary<int, int>();
        foreach (var s in Unv.ReadHeader(d, ref p))
        {
            if (s.Zero) continue;
            at[s.Index] = p;
            p += s.Index switch { 0 => 24, 1 => 4, 2 => 49, 4 => 8, 5 or 6 => 4, _ => throw new InvalidDataException($"cell data slot {s.Index}") };
        }
        if (p > d.Length) throw new InvalidDataException("cell data shorter than its values");
        return at;   // after them, the cell's own data: a zero int and a name for debugging (WalesS4HafrenSouth_MainGrid_L0_X-3_Y2)
    }

    static int CellDataOf(LegacyPackage pkg, string cell)
    {
        int c = pkg.FindExport(cell, Scenery.CellExportClass);
        return Enumerable.Range(0, pkg.ExportCount).Single(e => pkg.ExportClass(e) == CellDataClass && pkg.ExportOuter(e) == c + 1);
    }

    /// A cell's content bounds (UE cm), and whether its data has them.
    internal static (V3 lo, V3 hi)? ContentBounds(LegacyPackage pkg, string cell)
    {
        var d = pkg.GetExportData(CellDataOf(pkg, cell));
        if (!CellData(d).TryGetValue(2, out int at)) return null;
        double D(int k) => BinaryPrimitives.ReadDoubleLittleEndian(d.AsSpan(at + 8 * k));
        return (new V3(D(0), D(1), D(2)), new V3(D(3), D(4), D(5)));
    }

    /// Sets a cell's content bounds (UE cm), what the game knows of where its actors are.
    static void SetContentBounds(LegacyPackage pkg, string cell, V3 lo, V3 hi)
    {
        int e = CellDataOf(pkg, cell);
        var d = (byte[])pkg.GetExportData(e).Clone();
        if (!CellData(d).TryGetValue(2, out int at)) throw new InvalidDataException($"the cell {cell} has no content bounds");
        double[] v = [lo.X, lo.Y, lo.Z, hi.X, hi.Y, hi.Z];
        for (int k = 0; k < 6; k++) BinaryPrimitives.WriteDoubleLittleEndian(d.AsSpan(at + 8 * k), v[k]);
        pkg.SetExportData(e, d);
    }

    // ---------------- the shared level ----------------

    /// The host gameplay cell ready for Visuals.Build: the gameplay actors (returned) to take out once it has run, and
    /// the actor that owns what is drawn.
    public static List<int> BeforeVisuals(LegacyPackage cell, Options o)
    {
        var mappings = ReplayCameras.Mappings(o.Usmap);
        int level = Marshals.Level(cell), splines = Enumerable.Range(0, cell.ExportCount).Single(e => cell.ExportClass(e) == "SplinesActor");
        var gameplay = RaceSectors.Actors(cell, mappings, level, [splines]).Where(a => cell.ExportClass(a) != "WorldSettings").ToList();
        GameMeshInstances.AddStageActor(cell, mappings);
        return gameplay;
    }

    /// Saves the cell with the visuals as the shared level.
    public static void SaveShared(LegacyPackage cell, List<int> gameplay, string outRoot, string usmap)
    {
        var mappings = ReplayCameras.Mappings(usmap);
        Marshals.AsLevel(cell, SharedName, HostCell, mappings);
        Marshals.RemoveActors(cell, mappings, gameplay);
        cell.SaveTo(Path.Combine(outRoot, SharedLevel + ".umap"));
    }

    /// Streams the shared level in from the stage's persistent level (after the edits that read it from the host's), and
    /// has the gameplay cells taken from the grid and the marshals' cells loaded by their layer alone.
    public static void Stream(string outRoot, List<Drive> drives)
    {
        var dest = Path.Combine(outRoot, Scenery.Persistent + ".umap");
        var pkg = new LegacyPackage(File.Exists(dest) ? dest : throw new InvalidOperationException("a stage with variants needs --scenery (its cells' data layers)"));
        ServicePark.AddStreamingLevel(pkg, $"/Game/Levels/{World}/{SharedName}", World, SharedName + "Streaming", 0, 0, 0, 0);
        var host = ContentBounds(pkg, HostCell) ?? throw new InvalidDataException($"the gameplay cell {HostCell} has no content bounds");
        foreach (var d in drives.Where(d => d.OffGrid)) Unspatial(pkg, d.CellName, host.lo, host.hi);   // as the forward gameplay cell
        foreach (var d in drives)
            foreach (var (cell, (lo, hi)) in d.MarshalCells) Unspatial(pkg, cell, lo, hi);
        pkg.SaveTo(dest);
    }

    // ---------------- offline check (stage-check) ----------------

    /// The shared level holds what is drawn and no gameplay; each variant's cell is under its own name with its own layer,
    /// tells the game which cell it is and reads its own pacenotes. keptPacenotes (--keep-pacenotes): the full stage reads
    /// the game's own table, which the build does not write; the variants' copies of it are written as ever.
    public static int Check(string root, List<Drive> drives, string usmap, bool keptPacenotes, TextWriter w)
    {
        int fail = 0;
        void C(bool ok, string msg) { w.WriteLine($"{(ok ? "PASS" : "FAIL")} {msg}"); if (!ok) fail++; }
        var persistent = new LegacyPackage(HostPaths.Resolve(root, Scenery.Persistent));
        int Count(Func<int, bool> f) => Enumerable.Range(0, persistent.ExportCount).Count(f);

        var shared = new LegacyPackage(HostPaths.Resolve(root, SharedLevel));
        var listed = Actors(shared, ReplayCameras.Mappings(usmap));
        var gameplay = listed.Where(a => shared.ExportClass(a) is not ("WorldSettings" or "Actor") && !shared.ExportName(a).StartsWith("AcrMg")).Select(shared.ExportName).ToList();
        C(listed.Any(a => shared.ExportName(a) == GameMeshInstances.StageActor) && gameplay.Count == 0,
          $"variants: {SharedName} has {listed.Count} actors, none of them the gameplay's{(gameplay.Count > 0 ? ": " + string.Join(", ", gameplay.Take(5)) : "")}");
        C(Count(e => persistent.ExportName(e) == SharedName + "Streaming" && persistent.ExportClass(e) == "LevelStreamingAlwaysLoaded") == 1,
          $"variants: {SharedName} streamed in by the persistent level");
        bool Written(Drive d) => !(d.Full && keptPacenotes);
        string TableOf(Drive d) => Written(d) ? new LegacyPackage(HostPaths.Resolve(root, d.Pacenote)).PackageName : TablePackage;
        string Hash(Drive d) => Written(d)
            ? Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(Path.ChangeExtension(HostPaths.Resolve(root, d.Pacenote), ".uexp"))))[..8]
            : "the game's own, kept";
        foreach (var d in drives)
        {
            var cell = new LegacyPackage(HostPaths.Resolve(root, d.Cell));
            int e = Enumerable.Range(0, persistent.ExportCount).Single(x => persistent.ExportClass(x) == Scenery.CellExportClass && persistent.ExportName(x) == d.CellName);
            var layers = Scenery.CellLayers(persistent, persistent.GetExportData(e));
            C(layers.SequenceEqual([d.Layer]) && drives.Count(x => x.Layer == d.Layer) == 1 && d.Layer != HiddenLayer, $"variants: {d.Name} loads with {string.Join(", ", layers)} alone");
            C(IsUnspatial(persistent, d.CellName), $"variants: {d.Name}'s cell {d.CellName} loads by its layer alone, wherever the car is");
            var strange = drives.Where(x => x != d).Where(x => cell.Names.Any(n => n.Contains(x.CellName))
                || cell.GetExportData(Marshals.Level(cell)).AsSpan().IndexOf(Encoding.ASCII.GetBytes(x.CellName)) >= 0).Select(x => x.CellName).ToList();
            C(strange.Count == 0 && cell.GetExportData(Marshals.Level(cell)).AsSpan().IndexOf(Encoding.ASCII.GetBytes(d.CellName)) >= 0,
              $"variants: {d.Name}'s cell names itself {d.CellName}{(strange.Count > 0 ? $" and {string.Join(", ", strange)}" : "")}");
            string table = TableOf(d);
            C(cell.FindName(table) >= 0 && drives.Where(x => x != d).All(x => cell.FindName(TableOf(x)) < 0),
              $"variants: {d.Name}'s cell reads {table} ({Hash(d)})");
        }
        return fail;
    }

    /// Each drive's own objects (drive_objects, Visuals.DriveObjects.cs): its cell holds them as the build placed them
    /// (the knock-over actors and the solid ones by reference counted together), none of another drive's, and the shared
    /// level none of any drive's. A drive that lists some and has none placed fails; one left out is noted. cfg: the
    /// visuals config (the solid ones' check, GameMeshInstances.Check).
    public static int CheckObjects(string root, List<Drive> drives, JsonNode report, StageBuild.Placement pl, Toml cfg, Func<V3, bool> inPhysicsBounds, TextWriter w)
    {
        if (drives.All(d => d.Ir.DriveObjects is null)) return 0;
        int fail = 0;
        void C(bool ok, string msg) { w.WriteLine($"{(ok ? "PASS" : "FAIL")} {msg}"); if (!ok) fail++; }
        string[] Ids(Drive d) => [.. (d.Ir.DriveObjects ?? []).Select(i => i!["id"]!.GetValue<string>())];
        var all = drives.SelectMany(Ids).ToHashSet();
        var visuals = report["cell"]?["visuals"]?["objects"];
        var sharedIds = (visuals?["knock_over"]?["list"] as JsonArray ?? []).Select(x => x?["id"]?.GetValue<string>())
            .Concat((visuals?["by_reference"]?["component_list"] as JsonArray ?? []).SelectMany(c => c?["ids"] as JsonArray ?? []).Select(x => x?.GetValue<string>()))
            .OfType<string>().Where(all.Contains).ToList();
        var held = GameMeshInstances.Holding(new LegacyPackage(HostPaths.Resolve(root, SharedLevel)), all);
        C(sharedIds.Count == 0 && held.Count == 0, $"variants: {SharedName} holds none of the drives' own {all.Count} rally day items{(sharedIds.Count + held.Count > 0 ? ": " + string.Join(", ", sharedIds.Concat(held).Distinct().Take(5)) : "")}");
        foreach (var d in drives.Where(d => d.Ir.DriveObjects is not null))
        {
            var own = (d.Full ? report : report["variant_cells"]?[d.Name])?["cell"]?["drive_objects"];
            if (own is null) { C(false, $"variants: {d.Name} lists {Ids(d).Length} rally day items of its own, the build report none (build it again)"); continue; }
            var cell = new LegacyPackage(HostPaths.Resolve(root, d.Cell));
            int listed = own["listed"]!.GetValue<int>(), placed = own["placed"]!.GetValue<int>();
            var knocked = own["knock_over"]?["list"] as JsonArray ?? [];
            var byRef = (own["by_reference"]?["component_list"] as JsonArray ?? []).SelectMany(c => c?["ids"] as JsonArray ?? []).Select(x => x!.GetValue<string>()).ToList();
            int solid = own["solid"]?.GetValue<int>() ?? 0;
            var mine = GameMeshInstances.Holding(cell, Ids(d));
            var strange = GameMeshInstances.Holding(cell, all.Except(Ids(d)));
            string others = strange.Count > 0 ? ": " + string.Join(", ", strange.Take(5)) : "";
            if (own["off"] is { } off)   // built without objects: none expected, none of another drive's either
            {
                w.WriteLine($"NOTE variant {d.Name}: its {listed} own rally day items not built: {off}");
                C(mine.Count == 0 && strange.Count == 0, $"variants: {d.Name}'s cell holds none of the drives' own rally day items (built without objects){(mine.Count > 0 ? ": " + string.Join(", ", mine.Take(5)) : others)}");
                continue;
            }
            var notOwn = byRef.Where(id => !Ids(d).Contains(id)).ToList();
            if (notOwn.Count > 0) others += (others.Length > 0 ? ", " : ": ") + string.Join(", ", notOwn.Take(5));
            C(listed == Ids(d).Length && knocked.Count + byRef.Count == placed && byRef.Count == solid && byRef.Distinct().Count() == byRef.Count
              && mine.Count == knocked.Count && strange.Count == 0 && notOwn.Count == 0 && (placed > 0 || listed == 0),
              $"variants: {d.Name}'s cell holds {mine.Count + byRef.Count} of its {Ids(d).Length} own rally day items ({mine.Count} knock-over actors, {byRef.Count} solid by reference; " +
              $"{placed} of {listed} placed by the build), none of another drive's{others}" +
              (placed == 0 && listed > 0 ? $"; none placed: {string.Join("; ", (own["not_placed"] as JsonObject ?? []).Select(kv => kv.Value?.ToString()).Distinct().Take(3))}" : ""));
            fail += GameMeshInstances.CheckKnockOver(cell, d.Ir, pl, own["knock_over"], () => Program.Open(new Options()), w,
                                                     d.Ir.DriveObjects, ServiceParkObjects.FromJson(own["service_park_pad"]), $"{d.Name}'s own ");
            if (own["by_reference"] is JsonObject solidRep)   // the solid ones (their colliders: CheckColliders)
                fail += GameMeshInstances.Check(cell, d.Ir, pl, cfg, null, solidRep, inPhysicsBounds, () => Program.Open(new Options()), w, d.Ir.DriveObjects, $"variant {d.Name}'s own solid objects: ");
            foreach (var (id, why) in own["not_placed"] as JsonObject ?? []) w.WriteLine($"NOTE variant {d.Name}: {id} not placed: {why}");
        }
        return fail;
    }

    static List<int> Actors(LegacyPackage pkg, TypeMappings mappings)
    {
        int level = Marshals.Level(pkg);
        var stage = Enumerable.Range(0, pkg.ExportCount).Single(e => pkg.ExportName(e) == GameMeshInstances.StageActor && pkg.ExportClass(e) == "Actor");
        return RaceSectors.Actors(pkg, mappings, level, [stage]);
    }
}
