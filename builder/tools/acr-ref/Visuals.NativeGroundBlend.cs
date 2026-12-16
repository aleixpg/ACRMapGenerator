using System.Numerics;
using System.Text.Json.Nodes;
using CUE4Parse.FileProvider;
using CUE4Parse.UE4.Assets.Exports.Texture;

namespace AcrRef;

/// fork extension (IR stages): the native ground's textures blended near the road (NativeGround.Blend.cs): the ground's
/// sections and the ready-mixed textures. A mixed texture is made here from two of the game's, decoded from the player's
/// own install: the second's light grains show first as its share grows, so it comes through between the first's stones
/// and blades, not as a fog over them. Its ORM and normal map are mixed by the same mask. They are written into the
/// stage's own folder of the mod, as the ground bake's are.
internal static partial class Visuals
{
    sealed class GroundBlend
    {
        const int MaxSize = 1024, MapSize = 512;   // px, the colour and the maps (ORM, normal): a repeat is 4 m, the mixed strips are narrow

        SortedDictionary<(string cls, int variant), ProcMesh.Section> _parts = [];
        readonly NativeGround.Config _ng;
        readonly NativeGround.BlendConfig _cfg;
        readonly List<GroundLooks.Lining> _rocks;
        GroundBlend(NativeGround.Config ng, NativeGround.BlendConfig cfg, List<GroundLooks.Lining> rocks, Func<DefaultFileProvider> open) => (_ng, _cfg, _rocks, _open) = (ng, cfg, rocks, open);
        readonly SortedDictionary<Key, ProcMesh.Section> _mixed = [];
        /// A mixed section: the ground's class and texture (variant), what is blended into it and which of its textures, the step.
        readonly record struct Key(string Basis, int BasisVariant, string Over, int OverVariant, int Step) : IComparable<Key>
        {
            public int CompareTo(Key o) => (Basis, BasisVariant, Over, OverVariant, Step).CompareTo((o.Basis, o.BasisVariant, o.Over, o.OverVariant, o.Step));
        }
        readonly Dictionary<string, (string texture, double tileM)> _over = [];   // what is blended in, by its name in _mixed
        readonly JsonObject _rep = [];
        readonly Func<DefaultFileProvider> _open;

        /// The classes the blend draws, for their relief maps.
        public IEnumerable<string> Classes => _mixed.Keys.SelectMany(k => new[] { k.Basis, k.Over }).Distinct().Where(c => !c.StartsWith(RockPrefix));
        const string RockPrefix = "lining_";
        const double FewOf = 0.02;   // of the mixed triangles, and Few at least: a pair of textures with fewer is drawn as another of its kind
        const int Few = 1000;

        /// Before the ground is parted and cut: the shares of dirt and rock of its points, in the UV0 of its sections (the
        /// terrain, the rock's: the codes GroundRock...). Null when the config has no blend or there is no game to mix from.
        public static GroundBlend? Start(Options opt, ProcMesh.Section terrain, Dictionary<string, GroundLooks.Lining> looks, Func<DefaultFileProvider>? openGame)
        {
            if (opt.NativeGround is not { } path || openGame is null || NativeGround.Load(path) is var ng && NativeGround.BlendOf(ng) is null) return null;
            var g = new GroundBlend(ng, NativeGround.BlendOf(ng)!, looks.Where(x => x.Key.StartsWith("GroundRock")).Select(x => x.Value).Distinct().OrderBy(l => l.Name).ToList(), openGame);
            var clock = System.Diagnostics.Stopwatch.StartNew();
            // a code's class that slopes have too is blended as they are
            var coded = looks.Values.Distinct().Where(l => l.Name.StartsWith(NativeGround.LiningPrefix) && g.Blends(l.Name[NativeGround.LiningPrefix.Length..]));
            NativeGround.Bands(ng, [terrain, .. coded.Select(l => l.Section)], g._rocks.Select(l => l.Section).ToList());
            g._seconds = clock.Elapsed.TotalSeconds;
            return g;
        }

        double _seconds;

        public bool IsRock(GroundLooks.Lining l) => _rocks.Contains(l);

        /// Whether a class is ground by its slope: the others (the verge) keep their hard edge.
        bool Blends(string cls) => cls == _ng.Default || _ng.Classes[cls].SlopeDeg is not null;

        /// The ground's parts and the rock's sections cut and painted, in place; beside: what they share sides with (the road,
        /// its worn edge, the ditches). centre: the line the reach is from (UE cm).
        public void Apply(SortedDictionary<(string cls, int variant), ProcMesh.Section> parts, IEnumerable<ProcMesh.Section> beside, IEnumerable<Vector2> centre)
        {
            var clock = System.Diagnostics.Stopwatch.StartNew();
            _parts = parts;
            var from = parts.Where(p => Blends(p.Key.cls)).ToList();
            var ground = from.Select(p => p.Value).ToList(); var rock = _rocks.Select(l => l.Section).ToList();
            var route = new GroundLod.RouteDistance(centre, 200);
            double reach = _cfg.ReachM;
            NativeGround.Mesh m; int extra;
            while (true)   // nearer to the road only where it would take too many triangles
            {
                m = NativeGround.Weld(ground, rock, route.Metres, reach);
                extra = NativeGround.Refine(m, _cfg.SideCm, (float)reach, _cfg.MaxExtra);
                if (extra >= 0) break;
                reach *= 0.8;
            }
            extra += parts.Where(p => !Blends(p.Key.cls)).Select(p => p.Value).Concat(beside).Sum(s => NativeGround.Follow(m, s));
            foreach (var l in _rocks) _over[RockPrefix + l.Name] = (l.Texture, l.TileM);

            var ids = new Dictionary<(ProcMesh.Section, int), uint>();
            foreach (var s in ground.Concat(rock)) { s.Pos.Clear(); s.Nrm.Clear(); s.Uv.Clear(); s.Idx.Clear(); s.Rock.Clear(); }
            int mixed = 0;
            foreach (var t in m.Tri)
            {
                var into = SectionOf(m, t, (float)reach, i => from[i].Value, ref mixed);
                foreach (var v in (ReadOnlySpan<int>)[t.a, t.b, t.c])
                {
                    if (!ids.TryGetValue((into, v), out var nv))
                    {
                        ids[(into, v)] = nv = (uint)into.Pos.Count;
                        into.Pos.Add(m.Pos[v]); into.Nrm.Add(m.Nrm[v]); into.Uv.Add(Vector2.Zero);
                    }
                    into.Idx.Add(nv);
                }
            }
            JoinFew(mixed);
            _rep["reach_m"] = Math.Round(reach, 1); _rep["triangles_added"] = extra; _rep["triangles_mixed"] = mixed;
            _rep["seconds_mesh"] = Math.Round(_seconds + clock.Elapsed.TotalSeconds, 1);
        }

        /// Each pair of textures takes five mixed ones, however little ground it covers (grass on rock: 2% of SS4's mixed
        /// triangles, over a third of its textures). Those of few triangles join the most used pair of their kind: the same
        /// two classes, in other variants or with another rock.
        void JoinFew(int mixed)
        {
            static Key Pair(Key k) => k with { Step = 0 };
            var count = _mixed.GroupBy(x => Pair(x.Key)).ToDictionary(p => p.Key, p => p.Sum(x => x.Value.Idx.Count / 3));
            foreach (var kind in count.Keys.GroupBy(k => (k.Basis, k.Over.StartsWith(RockPrefix) ? "rock" : k.Over)).ToList())
            {
                var most = kind.OrderByDescending(k => count[k]).ThenBy(k => k).First();
                foreach (var from in kind.Where(k => k != most && count[k] < Math.Max(mixed * FewOf, Few)))
                    foreach (var (k, s) in _mixed.Where(x => Pair(x.Key) == from).ToList())
                    {
                        _mixed.Remove(k);
                        Append(At(_mixed, most with { Step = k.Step }), s);
                    }
            }
        }

        static T At<TK, T>(SortedDictionary<TK, T> d, TK k) where TK : notnull where T : new() => d.TryGetValue(k, out var v) ? v : d[k] = new T();

        /// of: the ground's section by its number, which a triangle out of reach stays in.
        ProcMesh.Section SectionOf(NativeGround.Mesh m, (int a, int b, int c, short of) t, float reach, Func<int, ProcMesh.Section> of, ref int mixed)
        {
            var (ng, rocks) = (_ng, _rocks);
            var middle = (m.Pos[t.a] + m.Pos[t.b] + m.Pos[t.c]) / 3;
            int Variant(string cls) => NativeGround.Variant(ng, ng.Classes[cls], middle.X, middle.Y);
            ProcMesh.Section Pure(string cls) => At(_parts, (cls, Variant(cls)));
            if (NativeGround.PaintOf(ng, m, t, reach) is not { } p) return t.of >= 0 ? rocks[t.of].Section : of(~t.of);
            if (p.Over is null) return Pure(p.Base);
            var over = p.Look >= 0 ? RockPrefix + rocks[p.Look].Name : p.Over;
            // a class in a game material has no texture to mix: the nearer of the two
            bool can = ng.Classes[p.Base].Material is null && (p.Look >= 0 || ng.Classes[over].Material is null);
            if (p.Step == NativeGround.Steps || !can && p.Step * 2 >= NativeGround.Steps) return p.Look >= 0 ? rocks[p.Look].Section : Pure(over);
            if (!can) return Pure(p.Base);
            mixed++;
            return At(_mixed, new Key(p.Base, Variant(p.Base), over, p.Look >= 0 ? 0 : Variant(over), p.Step));
        }

        /// The mixed sections with their textures and MICs, added to the native ground's.
        public void AddSections(Dr2Materials dr2, NativeRelief relief, Func<string, string, int> matPath,
                                List<(string name, ProcMesh.Section s, int mat)> secs, JsonArray list, JsonObject rep)
        {
            var ng = _ng;
            rep["blend"] = _rep;
            var clock = System.Diagnostics.Stopwatch.StartNew();
            string BasisTexture(Key k) => ng.Classes[k.Basis].Look(k.BasisVariant);
            string OverTexture(Key k) => _over.TryGetValue(k.Over, out var l) ? l.texture : ng.Classes[k.Over].Look(k.OverVariant);
            long bytes = 0;
            var made = new Dictionary<Key, Mix>();
            if (_mixed.Count > 0)
            {
                using var game = _open();
                var read = new Dictionary<string, UTexture2D>();   // one at a time from the game, the rest on all cores
                UTexture2D Read(string path) => read.TryGetValue(path, out var t) ? t : read[path] = Pair.Read(game, path);
                var pairs = _mixed.Keys.GroupBy(k => (a: BasisTexture(k), b: OverTexture(k))).Select(g => (keys: g.ToList(), two: new Pair(Read, g.Key.a, g.Key.b, relief))).ToList();
                Parallel.ForEach(pairs, p => p.two.Decode());
                foreach (var (k, mix) in pairs.SelectMany(p => p.keys.Select(k => (k, p.two))).AsParallel().Select(x => (x.k, x.two.At(x.k.Step / (float)NativeGround.Steps)))) made[k] = mix;
            }
            foreach (var (k, s) in _mixed)
            {
                double tile = ng.Repeat(ng.Classes[k.Basis]);   // the two in one texture: at the ground's repeat
                var uv = BoxUv(s, (float)(tile * 100));
                string name = $"blend_{k.Basis}_{k.BasisVariant}_{k.Over}_{k.OverVariant}_{k.Step}";
                var mix = made[k];
                string Tex(string suffix, Dds.Fmt fmt, bool linear, int size, List<byte[]> mips)
                {
                    bytes += mips.Sum(x => (long)x.Length);
                    return dr2.Texture("native_" + name + suffix, fmt, linear, size, size, mips);
                }
                var colour = Tex("", Dds.Fmt.BC1, false, mix.Size, mix.Colour);
                bool deep = mix.Orm is not null && mix.Normal is not null;
                if (deep) NativeGround.CreasedTangents(s);
                var mic = deep ? dr2.Mic("native_" + name, colour, Tex("_L", Dds.Fmt.BC1, true, mix.MapSize, mix.Orm!), Tex("_N", Dds.Fmt.BC5, true, mix.MapSize, mix.Normal!))
                               : dr2.Mic("native_" + name, colour);
                string section = NativeGround.SectionPrefix + name;
                secs.Add((section, s, matPath(mic, "MaterialInstanceConstant")));
                list.Add(new JsonObject { ["name"] = section, ["class"] = "blend", ["look"] = $"{BasisTexture(k)} + {k.Step}/{NativeGround.Steps} {OverTexture(k)}",
                                          ["tile_m"] = tile, ["triangles"] = s.Idx.Count / 3, ["uv"] = uv, ["relief"] = deep });
            }
            _rep["sections"] = _mixed.Count; _rep["texture_bytes"] = bytes; _rep["seconds_textures"] = Math.Round(clock.Elapsed.TotalSeconds, 1);
            _rep["summary"] = $"{_rep["triangles_mixed"]} triangles in {_mixed.Count} mixed textures ({bytes / 1048576} MB) within {_rep["reach_m"]} m of the road, {_rep["triangles_added"]} triangles added";
        }

        /// A mixed texture's mips (BC1, BC1, BC5); Orm and Normal null when one of the two has none.
        sealed record Mix(int Size, List<byte[]> Colour, int MapSize, List<byte[]>? Orm, List<byte[]>? Normal);

        /// Two game textures, decoded at one size, with their relief maps where both have them.
        sealed class Pair
        {
            readonly int _size;
            readonly UTexture2D[] _all;   // the two, then their ORMs and normal maps where both have them
            byte[] _a = [], _b = [];
            byte[]? _ormA, _ormB, _nrmA, _nrmB;
            float[] _grain = [];   // over the share: where the second shows sooner (+) or later
            static readonly float[] Linear = Enumerable.Range(0, 256).Select(i => MathF.Pow(i / 255f, 2.2f)).ToArray();

            public Pair(Func<string, UTexture2D> read, string a, string b, NativeRelief relief)
            {
                string[] maps = relief.Maps(a) is { } ra && relief.Maps(b) is { } rb ? [ra.Orm, rb.Orm, ra.Normal, rb.Normal] : [];
                _all = new[] { a, b }.Concat(maps).Select(read).ToArray();
                _size = Common(_all);
            }

            /// Before At: the textures' texels.
            public void Decode()
            {
                (_a, _b) = (Decode(_all[0]), Decode(_all[1]));
                if (_all.Length > 2) (_ormA, _ormB, _nrmA, _nrmB) = (Decode(_all[2]), Decode(_all[3]), Decode(_all[4]), Decode(_all[5]));
                var (ga, gb) = (Grain(_a), Grain(_b));
                _grain = ga.Zip(gb, (x, y) => y * 1.6f - x * 0.8f).ToArray();
            }

            public static UTexture2D Read(DefaultFileProvider game, string path) =>
                game.LoadPackage(GameMesh.PackagePath(path)).GetExports().OfType<UTexture2D>().FirstOrDefault()
                ?? throw new InvalidDataException($"native ground blend: {path}: no Texture2D");

            static IEnumerable<int> Sizes(UTexture2D t) => t.PlatformData!.Mips.Where(m => m.SizeX == m.SizeY && m.SizeX <= MaxSize && m.BulkData?.Data is { Length: > 0 }).Select(m => m.SizeX);

            static int Common(IReadOnlyList<UTexture2D> all) => all.Select(Sizes).Aggregate((x, y) => x.Intersect(y)).DefaultIfEmpty(0).Max() is > 3 and var s ? s
                : throw new InvalidDataException($"native ground blend: no square mip of one size up to {MaxSize} px in {string.Join(", ", all.Select(t => t.Name))}");

            byte[] Decode(UTexture2D t)
            {
                var fmt = t.PlatformData!.PixelFormat.ToString() switch
                {
                    "PF_DXT1" => Dds.Fmt.BC1, "PF_DXT5" => Dds.Fmt.BC3, "PF_BC5" => Dds.Fmt.BC5,
                    var f => throw new InvalidDataException($"native ground blend: {t.Name} is {f}, not BC1, BC3 or BC5"),
                };
                var mip = t.PlatformData.Mips.First(m => m.SizeX == _size && m.SizeY == _size);
                return Dds.DecodeBlocks(fmt, mip.BulkData!.Data!, _size, _size);
            }

            /// How much lighter than its mean each texel is.
            static float[] Grain(byte[] px)
            {
                var g = new float[px.Length / 4];
                for (int i = 0; i < g.Length; i++) g[i] = MathF.Pow((Linear[px[i * 4]] + Linear[px[i * 4 + 1]] + Linear[px[i * 4 + 2]]) / 3, 0.45f);
                float mean = g.Average();
                for (int i = 0; i < g.Length; i++) g[i] -= mean;
                return g;
            }

            /// The second's share `w` blended into the first.
            public Mix At(float w)
            {
                var mask = _grain.Select(g => Math.Clamp(w * 1.6f - 0.2f + g, 0, 1)).Select(x => x * x * (3 - 2 * x)).ToArray();
                byte[] Mixed(byte[] a, byte[] b, bool light)
                {
                    var o = new byte[a.Length];
                    for (int i = 0; i < o.Length; i++)
                    {
                        float k = i % 4 == 3 ? 0 : mask[i / 4];
                        o[i] = k <= 0 ? a[i] : k >= 1 ? b[i]
                            : (byte)(light ? MathF.Pow(Linear[a[i]] * (1 - k) + Linear[b[i]] * k, 1 / 2.2f) * 255 + 0.5f : a[i] * (1 - k) + b[i] * k + 0.5f);
                    }
                    return o;
                }
                var colour = Dds.Chain(Dds.Fmt.BC1, Mixed(_a, _b, true), _size, _size);
                if (_ormA is null) return new Mix(_size, colour, 0, null, null);
                var (orm, normal, size) = (Mixed(_ormA, _ormB!, false), Mixed(_nrmA!, _nrmB!, false), _size);
                while (size > MapSize) { orm = Dds.Half(orm, size, size).px; (normal, size, _) = Dds.Half(normal, size, size); }
                return new Mix(_size, colour, size, Dds.Chain(Dds.Fmt.BC1, orm, size, size), Dds.Chain(Dds.Fmt.BC5, normal, size, size));
            }
        }
    }
}
