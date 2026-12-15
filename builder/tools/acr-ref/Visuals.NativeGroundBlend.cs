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

        public SortedDictionary<(string cls, int variant), ProcMesh.Section> Parts = [];
        readonly SortedDictionary<Key, ProcMesh.Section> _mixed = [];
        /// A mixed section: the ground's class and texture (variant), what is blended into it and which of its textures, the step.
        readonly record struct Key(string Basis, int BasisVariant, string Over, int OverVariant, int Step) : IComparable<Key>
        {
            public int CompareTo(Key o) => (Basis, BasisVariant, Over, OverVariant, Step).CompareTo((o.Basis, o.BasisVariant, o.Over, o.OverVariant, o.Step));
        }
        readonly Dictionary<string, (string texture, double tileM)> _over = [];   // what is blended in, by its name in _mixed
        readonly JsonObject _rep = [];
        Func<DefaultFileProvider>? _open;

        /// The classes the blend draws, for their relief maps.
        public IEnumerable<string> Classes => _mixed.Keys.SelectMany(k => new[] { k.Basis, k.Over }).Distinct().Where(c => !c.StartsWith(RockPrefix));
        const string RockPrefix = "lining_";

        /// The terrain and the rock's sections (looks: the codes GroundRock...) cut and painted; the rock sections take
        /// what is left rock alone. Null when the config has no blend or there is nothing to keep it by.
        public static GroundBlend? Make(NativeGround.Config ng, ProcMesh.Section terrain, Dictionary<string, GroundLooks.Lining> looks,
                                        IReadOnlyList<ProcMesh.Section>? roads, IEnumerable<Vector2>? centre, Func<DefaultFileProvider>? openGame)
        {
            if (NativeGround.BlendOf(ng) is not { } cfg || centre is null || openGame is null) return null;
            var clock = System.Diagnostics.Stopwatch.StartNew();
            var g = new GroundBlend { _open = openGame };
            var rocks = looks.Where(x => x.Key.StartsWith("GroundRock")).Select(x => x.Value).Distinct().OrderBy(l => l.Name).ToList();
            var rest = looks.Values.Distinct().Except(rocks).Select(l => l.Section).Concat(roads ?? []).ToList();
            var route = new GroundLod.RouteDistance(centre, 200);
            double reach = cfg.ReachM;
            NativeGround.Mesh m; int extra;
            while (true)   // nearer to the road only where it would take too many triangles
            {
                m = NativeGround.Weld(ng, terrain, rocks.Select(l => l.Section).ToList(), route.Metres, reach);
                extra = NativeGround.Refine(m, cfg.SideCm, (float)reach, cfg.MaxExtra);
                if (extra >= 0) break;
                reach *= 0.8;
            }
            extra += rest.Sum(s => NativeGround.Follow(m, s));
            foreach (var l in rocks) g._over[RockPrefix + l.Name] = (l.Texture, l.TileM);

            var ids = new Dictionary<(ProcMesh.Section, int), uint>();
            foreach (var s in rocks.Select(l => l.Section)) { s.Pos.Clear(); s.Nrm.Clear(); s.Uv.Clear(); s.Idx.Clear(); s.Rock.Clear(); }
            int mixed = 0;
            foreach (var t in m.Tri)
            {
                var into = g.SectionOf(ng, m, t, (float)reach, rocks, ref mixed);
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
            g._rep["reach_m"] = Math.Round(reach, 1); g._rep["triangles_added"] = extra; g._rep["triangles_mixed"] = mixed;
            g._rep["seconds_mesh"] = Math.Round(clock.Elapsed.TotalSeconds, 1);
            return g;
        }

        static T At<TK, T>(SortedDictionary<TK, T> d, TK k) where TK : notnull where T : new() => d.TryGetValue(k, out var v) ? v : d[k] = new T();

        ProcMesh.Section SectionOf(NativeGround.Config ng, NativeGround.Mesh m, (int a, int b, int c, sbyte rock) t, float reach,
                                   List<GroundLooks.Lining> rocks, ref int mixed)
        {
            var middle = (m.Pos[t.a] + m.Pos[t.b] + m.Pos[t.c]) / 3;
            int Variant(string cls) => NativeGround.Variant(ng, ng.Classes[cls], middle.X, middle.Y);
            ProcMesh.Section Pure(string cls) => At(Parts, (cls, Variant(cls)));
            if (NativeGround.PaintOf(ng, m, t, reach) is not { } p)   // out of reach: as without the blend
                return t.rock >= 0 ? rocks[t.rock].Section : Pure(NativeGround.BySlope(ng, m.Nrm[t.a] + m.Nrm[t.b] + m.Nrm[t.c]).Name);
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
        public void AddSections(NativeGround.Config ng, Dr2Materials dr2, NativeRelief relief, Func<string, string, int> matPath,
                                List<(string name, ProcMesh.Section s, int mat)> secs, JsonArray list, JsonObject rep)
        {
            rep["blend"] = _rep;
            var clock = System.Diagnostics.Stopwatch.StartNew();
            string BasisTexture(Key k) => ng.Classes[k.Basis].Look(k.BasisVariant);
            string OverTexture(Key k) => _over.TryGetValue(k.Over, out var l) ? l.texture : ng.Classes[k.Over].Look(k.OverVariant);
            long bytes = 0;
            var made = new Dictionary<Key, Mix>();
            if (_mixed.Count > 0)
            {
                using var game = _open!();
                foreach (var pair in _mixed.Keys.GroupBy(k => (a: BasisTexture(k), b: OverTexture(k))))
                {
                    var two = new Pair(game, pair.Key.a, pair.Key.b, relief);
                    foreach (var (k, mix) in pair.AsParallel().Select(k => (k, two.At(k.Step / (float)NativeGround.Steps)))) made[k] = mix;
                }
            }
            foreach (var (k, s) in _mixed)
            {
                double tile = ng.Repeat(ng.Classes[k.Basis]);   // the two in one texture: at the ground's repeat
                var uv = BoxUv(s, (float)(tile * 100));
                string name = $"blend_{k.Basis}_{k.BasisVariant}_{k.Over.Replace(RockPrefix, "")}_{k.OverVariant}_{k.Step}";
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
            readonly byte[] _a, _b;
            readonly byte[]? _ormA, _ormB, _nrmA, _nrmB;
            readonly float[] _grain;   // over the share: where the second shows sooner (+) or later
            static readonly float[] Linear = Enumerable.Range(0, 256).Select(i => MathF.Pow(i / 255f, 2.2f)).ToArray();

            public Pair(DefaultFileProvider game, string a, string b, NativeRelief relief)
            {
                var (ta, tb) = (Read(game, a), Read(game, b));
                var sizes = new List<UTexture2D> { ta, tb };
                if (relief.Maps(a) is { } ra && relief.Maps(b) is { } rb)
                {
                    var maps = new[] { ra.Orm, rb.Orm, ra.Normal, rb.Normal }.Select(x => Read(game, x)).ToList();
                    _size = Common([.. sizes, .. maps]);
                    (_ormA, _ormB, _nrmA, _nrmB) = (Decode(maps[0]), Decode(maps[1]), Decode(maps[2]), Decode(maps[3]));
                }
                else _size = Common(sizes);
                (_a, _b) = (Decode(ta), Decode(tb));
                var (ga, gb) = (Grain(_a), Grain(_b));
                _grain = ga.Zip(gb, (x, y) => y * 1.6f - x * 0.8f).ToArray();
            }

            static UTexture2D Read(DefaultFileProvider game, string path) =>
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
