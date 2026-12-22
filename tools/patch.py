"""Autobattle mod patcher for Wartales hlboot.dat (HashLink bytecode v7).

Applies the mod to whatever hlboot.dat is given, locating game functions by
name (not by index) so it keeps working across game updates where possible.
Missing hooks produce warnings instead of aborting.

usage: patch.py <original hlboot.dat> <output hlboot.dat>
"""
from i18n import tr, MOD_FOLDER, rel
import sys

from crashlink import core

MOD_VERSION = "1.29"
WARNINGS = []


def warn(msg):
    WARNINGS.append(msg)
    print("WARNING:", msg)


class Ctx:
    def __init__(self, code):
        self.code = code
        self.S = code.strings.value
        self._funcs = None

    # ---- lookup helpers -------------------------------------------------
    def type_index(self, pred):
        for i, t in enumerate(self.code.types):
            if pred(t):
                return i
        return None

    def kind_type(self, kind):
        return self.type_index(lambda t: t.kind.value == kind and t.definition is not None
                               and not getattr(t.definition, "__dict__", None))

    def obj_type(self, name):
        S = self.S
        return self.type_index(lambda t: isinstance(t.definition, core.Obj) and S[t.definition.name.value] == name)

    def method(self, cls, name):
        """findex of method `name` of class `cls` (use "$Cls" for statics)."""
        if not hasattr(self, "_hdr"):
            import re
            from crashlink import disasm
            self._hdr = {}
            rx = re.compile(r"^f@(\d+) (?:static )?(\S+) \(")
            for f in self.code.functions:
                m = rx.match(disasm.func_header(self.code, f))
                if m:
                    self._hdr.setdefault(m.group(2), int(m.group(1)))
        hit = self._hdr.get(cls + "." + name)
        if hit is not None:
            return hit
        S = self.S
        for t in self.code.types:
            d = t.definition
            if isinstance(d, core.Obj) and S[d.name.value] == cls:
                for p in d.protos:
                    if S[p.name.value] == name:
                        return p.findex.value
                for b in d.bindings:
                    fld = b.field.value
                    # bindings map a field index to a function
                    names = [S[x.name.value] for x in d.fields]
                    if fld < len(names) and names[fld] == name:
                        return b.findex.value
        return None

    def function(self, findex):
        if self._funcs is None:
            self._funcs = {f.findex.value: f for f in self.code.functions}
        return self._funcs.get(findex)

    def string(self, s):
        return self.code.strings.find_or_add(s)

    def int_index(self, v):
        for i, x in enumerate(self.code.ints):
            if x.value == v:
                return i
        si = core.SerialisableInt()
        si.length = 4
        si.value = v
        self.code.ints.append(si)
        return len(self.code.ints) - 1

    def string_global(self, s):
        """A Haxe String object constant, the way the compiler emits literals:
        a global of type String initialised by a constant (string index, UTF-16 length).
        Load it with GetGlobal (the `String` opcode only yields raw bytes)."""
        if not hasattr(self, "_sglob"):
            self._sglob = {}
        if s in self._sglob:
            return self._sglob[s]
        code = self.code
        t_string = self.obj_type("String")
        sidx = self.string(s)
        g = len(code.global_types)
        code.global_types.append(core.tIndex(t_string))
        c = core.Constant()
        c._global = core.gIndex(g)
        # String fields are (bytes, length): bytes -> string index, I32 -> index into the ints pool
        c.fields = [core.VarInt(sidx), core.VarInt(self.int_index(len(s.encode("utf-16-le")) // 2))]
        code.constants.append(c)
        self._sglob[s] = g
        return g

    def new_reg(self, fn, tindex):
        fn.regs.append(core.tIndex(tindex))
        return len(fn.regs) - 1


def op(name, **kw):
    spec = core.opcodes[name] if hasattr(core, "opcodes") else None
    from crashlink.opcodes import opcodes as OPS
    df = {}
    for k, kind in OPS[name].items():
        v = kw[k]
        cls = core.Opcode.TYPE_MAP[kind]
        if kind == "Regs":
            obj = core.Regs()
            obj.value = [core.Reg(x) for x in v]
        else:
            obj = cls(v) if not isinstance(v, cls) else v
        df[k] = obj
    return core.Opcode(name, df)


def find_static_fun(ctx, cls, name):
    f = ctx.method(cls, name)
    if f is None:
        warn("function %s.%s not found" % (cls, name))
    return f


def patch_loaded_marker(ctx):
    """Stage 1: at game start write _autobattle_mod/loaded.txt (exceptions swallowed)."""
    main = find_static_fun(ctx, "$Main", "main")
    save = find_static_fun(ctx, "sys.io.$File", "saveContent")
    if main is None or save is None:
        warn("stage1 marker hook skipped")
        return
    fn = ctx.function(main)
    getcwd = find_static_fun(ctx, "$Sys", "getCwd")
    progpath = find_static_fun(ctx, "$Sys", "programPath")
    sadd = find_static_fun(ctx, "$String", "__add__")
    t_string = ctx.obj_type("String")
    t_dyn = ctx.type_index(lambda t: t.kind.value == 9)
    t_void = ctx.type_index(lambda t: t.kind.value == 0)
    r_path = ctx.new_reg(fn, t_string)
    r_text = ctx.new_reg(fn, t_string)
    r_cwd = ctx.new_reg(fn, t_string)
    r_exe = ctx.new_reg(fn, t_string)
    r_tmp = ctx.new_reg(fn, t_string)
    r_void = ctx.new_reg(fn, t_void)
    r_exc = ctx.new_reg(fn, t_dyn)
    s_path = ctx.string_global(MOD_FOLDER + "/loaded.txt")
    s_text = ctx.string_global("modpack %s loaded\n" % MOD_VERSION)

    def guarded(block):
        # Trap; block; EndTrap  -> on exception continue right after EndTrap
        return [op("Trap", exc=r_exc, offset=len(block) + 1)] + block + [op("EndTrap", exc=r_exc)]

    new_ops = guarded([
        op("GetGlobal", dst=r_path, **{"global": s_path}),
        op("GetGlobal", dst=r_text, **{"global": s_text}),
        op("Call2", dst=r_void, fun=save, arg0=r_path, arg1=r_text),
    ])
    if None not in (getcwd, progpath, sadd):
        import os
        if os.environ.get("AB_DIAG_THROW"):
            # diagnostic: deliberately abort the game at startup with cwd/exe in the message
            r_d = ctx.new_reg(fn, t_dyn)
            new_ops += [
                op("Call0", dst=r_cwd, fun=getcwd),
                op("Call0", dst=r_exe, fun=progpath),
                op("GetGlobal", dst=r_text, **{"global": ctx.string_global("AUTOBATTLE TEST cwd=")}),
                op("Call2", dst=r_text, fun=sadd, arg0=r_text, arg1=r_cwd),
                op("GetGlobal", dst=r_tmp, **{"global": ctx.string_global(" exe=")}),
                op("Call2", dst=r_text, fun=sadd, arg0=r_text, arg1=r_tmp),
                op("Call2", dst=r_text, fun=sadd, arg0=r_text, arg1=r_exe),
                op("ToDyn", dst=r_d, src=r_text),
                op("Throw", exc=r_d),
            ]
            print("DIAGNOSTIC THROW enabled")
    for i, o in enumerate(new_ops):
        fn.insert_op(ctx.code, i, o)
    # keep debug var-assign op indices pointing at the same original ops
    if fn.assigns:
        shifted = []
        # stored raw as (op index + 1); 0 means "function argument" -> leave it
        def sh(v):
            return core.VarInt(v.value + len(new_ops)) if v.value >= 1 else v
        for a in fn.assigns:
            shifted.append((a[0], sh(a[1])) + tuple(sh(x) for x in a[2:]))
        fn.assigns = shifted
    print("stage1 marker hook installed in $Main.main (f@%d)" % main)


MODS = [  # (ini key, title)
    ("autobattle", tr("1 автобой", '1 autobattle')),
    ("autobattle_captures", tr("2 пленники в автобое", '2 captures in autobattle')),
    ("shops", tr("3 магазины: множитель товаров + ресток", '3 shops: goods multiplier + restock')),
    ("levels", tr("4 макс. уровень 20 + уровень снаряжения 15", '4 max level 20 + gear level 15')),
    ("perk18", tr("5 навык Элита (18 уровень)", '5 Elite skill (level 18)')),
    ("horse18", tr("6 навык пони Неутомимый скакун (18 уровень)", '6 pony skill Tireless Steed (level 18)')),
    ("lance_str", tr("7 копья и конный бой от силы вместо ловкости", '7 lances and mounted combat use Strength instead of Dexterity')),
    ("patrols", tr("8 число патрулей, пока отряд в розыске", '8 guard patrols while the troop is wanted')),
    ("formation", tr("9 расстановка отряда в бою по списку персонажей", '9 troop battle placement by the companions list')),
]


def parse_mult(v):
    """shops_multiply: whole number; a fraction is cut down (2.7 -> 2); below 1 or unreadable -> 1; max 1000"""
    v = v.strip().replace(",", ".")
    try:
        f = float(v)
    except ValueError:
        warn(tr("shops_multiply = %s - не число, беру 1", 'shops_multiply = %s - not a number, using 1') % v)
        return 1
    if f != f or f in (float("inf"), float("-inf")):
        warn(tr("shops_multiply = %s - не число, беру 1", 'shops_multiply = %s - not a number, using 1') % v)
        return 1
    if f > 1000:
        warn(tr("shops_multiply = %s - больше 1000 (переполнение счетчиков игры), беру 1000", "shops_multiply = %s - above 1000 (the game's counters would overflow), using 1000") % v)
        return 1000
    if f != int(f):
        warn(tr("shops_multiply = %s - дробное, беру %d", 'shops_multiply = %s - fractional, using %d') % (v, max(1, int(f))))
    return max(1, int(f))


def parse_count(v, key, default, hi=1000):
    """whole number 0..hi; a fraction is cut down; unreadable -> default"""
    v = v.strip().replace(",", ".")
    try:
        f = float(v)
    except ValueError:
        warn(tr("%s = %s - не число, беру %d", '%s = %s - not a number, using %d') % (key, v, default))
        return default
    if f != f or f in (float("inf"), float("-inf")):
        warn(tr("%s = %s - не число, беру %d", '%s = %s - not a number, using %d') % (key, v, default))
        return default
    if f < 0 or f > hi:
        c = int(min(hi, max(0, f)))
        warn(tr("%s = %s - вне 0..%d, беру %d", '%s = %s - outside 0..%d, using %d') % (key, v, hi, c))
        return c
    if f != int(f):
        warn(tr("%s = %s - дробное, беру %d", '%s = %s - fractional, using %d') % (key, v, int(f)))
    return int(f)


def parse_pct(v, key, default):
    """percent parameter: number 0..100 (fraction allowed: 7.5); unreadable -> default"""
    v = v.strip().replace(",", ".").rstrip("%").strip()
    try:
        f = float(v)
    except ValueError:
        warn(tr("%s = %s - не число, беру %g", '%s = %s - not a number, using %g') % (key, v, default))
        return default
    if f != f or f in (float("inf"), float("-inf")):
        warn(tr("%s = %s - не число, беру %g", '%s = %s - not a number, using %g') % (key, v, default))
        return default
    if f < 0 or f > 100:
        c = min(100.0, max(0.0, f))
        warn(tr("%s = %s - вне 0..100, беру %g", '%s = %s - outside 0..100, using %g') % (key, v, c))
        f = c
    return int(f) if f == int(f) else f


def read_mods(quiet=False):
    """_autobattle_mod/mods.ini, section [mods], key = 1/0. Missing file or key -> on."""
    import configparser, os
    ini = os.environ.get("MODPACK_INI") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mods.ini")
    on = {k: True for k, _ in MODS}
    on["shops_multiply"] = 4
    on["per_horse_less_tired"] = 10
    on["max_prisoners"] = 8
    on["wanted_patrols"] = 25
    on["formation_link_cells"] = 8
    on["wanted_patrols_per_road"] = 3
    on["wanted_patrols_spawn_speed"] = 3
    on["wanted_patrols_spacing"] = 50
    on["wanted_patrols_min_distance"] = 80
    on["wanted_patrols_spawn_visible"] = True
    on["wanted_patrols_any_road"] = True
    if os.path.exists(ini):
        cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
        raw = open(ini, "rb").read()
        for enc in ("utf-8-sig", "cp1251"):
            try:
                cp.read_string(raw.decode(enc))
                break
            except (UnicodeDecodeError, configparser.Error):
                cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
        if cp.has_section("mods"):
            for k, _ in MODS:
                v = cp.get("mods", k, fallback="1").strip().lower()
                on[k] = v in ("1", "yes", "true", "on", "да")
            on["shops_multiply"] = parse_mult(cp.get("mods", "shops_multiply", fallback="4"))
            on["wanted_patrols_spacing"] = parse_count(cp.get("mods", "wanted_patrols_spacing", fallback="50"),
                                                       "wanted_patrols_spacing", 50, hi=1000)
            on["wanted_patrols_min_distance"] = parse_count(cp.get("mods", "wanted_patrols_min_distance", fallback="80"),
                                                            "wanted_patrols_min_distance", 80, hi=299)
            on["wanted_patrols_spawn_visible"] = cp.get("mods", "wanted_patrols_spawn_visible", fallback="1").strip().lower() \
                in ("1", "yes", "true", "on", "да")
            on["wanted_patrols_any_road"] = cp.get("mods", "wanted_patrols_any_road", fallback="1").strip().lower() \
                in ("1", "yes", "true", "on", "да")
            on["wanted_patrols_spawn_speed"] = parse_count(cp.get("mods", "wanted_patrols_spawn_speed", fallback="3"),
                                                           "wanted_patrols_spawn_speed", 3, hi=100)
            if on["wanted_patrols_spawn_speed"] < 1:
                warn(tr("wanted_patrols_spawn_speed меньше 1, беру 1 (как в игре)", 'wanted_patrols_spawn_speed below 1, using 1 (as in the game)'))
                on["wanted_patrols_spawn_speed"] = 1
            on["wanted_patrols_per_road"] = parse_count(cp.get("mods", "wanted_patrols_per_road", fallback="3"),
                                                        "wanted_patrols_per_road", 3, hi=100)
            on["formation_link_cells"] = parse_count(cp.get("mods", "formation_link_cells", fallback="8"),
                                                     "formation_link_cells", 8, hi=100)
            on["wanted_patrols"] = parse_count(cp.get("mods", "wanted_patrols", fallback="25"), "wanted_patrols", 25, hi=100)
            on["max_prisoners"] = parse_count(cp.get("mods", "max_prisoners", fallback="8"), "max_prisoners", 8)
            on["per_horse_less_tired"] = parse_pct(cp.get("mods", "per_horse_less_tired", fallback="10"),
                                                   "per_horse_less_tired", 10)
    elif not quiet:
        print(tr("mods.ini не найден, включаю все моды", 'mods.ini not found, enabling all mods'))
    if on["autobattle_captures"] and not on["autobattle"]:
        warn(tr("autobattle_captures=1 работает только вместе с autobattle=1 - пленники выключены", 'autobattle_captures=1 needs autobattle=1 - captures disabled'))
        on["autobattle_captures"] = False
    if on["perk18"] and not on["levels"]:
        if not quiet:
            warn(tr("perk18=1 работает только вместе с levels=1 - перк выключен", 'perk18=1 needs levels=1 - the perk is disabled'))
        on["perk18"] = False
    if on["horse18"] and not on["levels"]:
        if not quiet:
            warn(tr("horse18=1 работает только вместе с levels=1 - навык пони выключен", 'horse18=1 needs levels=1 - the pony skill is disabled'))
        on["horse18"] = False
    if quiet:
        return on
    for k, title in MODS:
        print(tr("мод %-22s %s", 'mod %-22s %s') % (title, tr("ВКЛ", 'ON') if on[k] else tr("выкл", 'off')))
    if on["autobattle_captures"]:
        print(tr("автозахват: не больше %d пленников в отряде", 'auto-capture: at most %d prisoners in the troop') % on["max_prisoners"])
    if on["shops"]:
        print(tr("множитель товаров в магазинах: x%d", 'shop goods multiplier: x%d') % on["shops_multiply"])
    if on["patrols"]:
        print(tr("патрулей, пока отряд в розыске: %d, на одной дороге до %d, появляются в %d раз(а) чаще", 'patrols while wanted: %d, up to %d per road, appearing %d times as often')
              % (on["wanted_patrols"], on["wanted_patrols_per_road"], on["wanted_patrols_spawn_speed"]))
        print(tr("  появление патрулей в розыске: не ближе %d к отряду, друг от друга не ближе %d, в видимой части экрана: %s", '  patrol spawn while wanted: not closer than %d to the troop, %d apart, on screen allowed: %s')
              % (on["wanted_patrols_min_distance"], on["wanted_patrols_spacing"],
                 tr("да", 'yes') if on["wanted_patrols_spawn_visible"] else tr("нет", 'no')))
    if on["horse18"]:
        print(tr("снижение усталости за пони с навыком: %g%%", 'fatigue reduction per pony with the skill: %g%%') % on["per_horse_less_tired"])
    return on


def patch_cdb_hash(code, skills, data=()):
    """$Main.setLang sets Main.cdbModified (warning "some game files are installed incorrectly" + modded flag
    in bug reports) when Sha1(data.cdb) differs from a built-in hash. res1.pak replaces data.cdb, so the
    built-in hash is replaced by the hash of our data.cdb (level-18 template and data mods)."""
    import os, re, hlasm, respak
    x = hlasm.Ctx(code)
    game = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        h = respak.cdb_sha1(game, skills, data)
        fn = x.function(x.fn("$Main.setLang"))
    except (SystemExit, Exception) as e:
        warn("cdb hash not patched: %s" % e)
        return
    S = code.strings.value
    hexre = re.compile(r"^[0-9a-f]{40}$")
    consts = {c._global.value: S[c.fields[0].value] for c in code.constants if len(c.fields) == 2}
    n = 0
    for o in fn.ops:
        if o.op == "GetGlobal" and hexre.match(consts.get(o.df["global"].value, "") or ""):
            o.df["global"].value = x.string_global(h)
            n += 1
    if n != 1:
        warn("cdb hash: %d candidates in $Main.setLang" % n)
    else:
        print("res1: data.cdb hash -> %s" % h)


def main():
    src, dst = sys.argv[1], sys.argv[2]
    on = read_mods()
    code = core.Bytecode.from_path(src)
    ctx = Ctx(code)
    patch_loaded_marker(ctx)
    import hlasm
    if on["autobattle"]:
        import mod_autobattle
        try:
            mod_autobattle.apply(hlasm.Ctx(code), captures=on["autobattle_captures"],
                                 max_prisoners=on["max_prisoners"])
        except hlasm.PatchError as e:
            warn("autobattle not installed: %s" % e)
    if on["shops"]:
        import mod_shops
        try:
            mod_shops.apply(hlasm.Ctx(code), mult=on["shops_multiply"])
        except hlasm.PatchError as e:
            warn("shops mod not installed: %s" % e)
    if on["levels"] or on["perk18"]:
        import mod_levels
        try:
            mod_levels.apply(hlasm.Ctx(code), levels=on["levels"], perk=on["perk18"])
        except hlasm.PatchError as e:
            warn("levels mod not installed: %s" % e)
    if on["horse18"]:
        import mod_horse
        try:
            mod_horse.apply(hlasm.Ctx(code), per_horse_pct=on["per_horse_less_tired"])
        except hlasm.PatchError as e:
            warn("horse18 not installed: %s" % e)
    if on["patrols"]:
        import mod_patrols
        try:
            mod_patrols.apply(hlasm.Ctx(code), wanted_patrols=on["wanted_patrols"],
                              per_road=on["wanted_patrols_per_road"],
                              spawn_speed=on["wanted_patrols_spawn_speed"],
                              spacing=on["wanted_patrols_spacing"], min_dist=on["wanted_patrols_min_distance"],
                              visible=on["wanted_patrols_spawn_visible"], any_road=on["wanted_patrols_any_road"])
        except hlasm.PatchError as e:
            warn("patrols not installed: %s" % e)
    if on["formation"]:
        import mod_formation
        try:
            mod_formation.apply(hlasm.Ctx(code), link_cells=max(1, on["formation_link_cells"]))
        except hlasm.PatchError as e:
            warn("formation not installed: %s" % e)
    if on["lance_str"]:
        import mod_lance
        try:
            mod_lance.apply(hlasm.Ctx(code))
        except hlasm.PatchError as e:
            warn("lance_str (rider Strength) not installed: %s" % e)
    import respak
    skills = respak.enabled_skills(on)  # level-18 template of the levels mod (res1.pak)
    data = respak.enabled_data(on)      # data-only mods in the same res1.pak (mod 7 lance_str)
    if skills or data:
        patch_cdb_hash(code, skills, data)
    data = code.serialise()
    # sanity: the result must parse again
    core.Bytecode.from_bytes(data)
    open(dst, "wb").write(data)
    print("written %s (%d bytes), %d warning(s)" % (rel(dst), len(data), len(WARNINGS)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
