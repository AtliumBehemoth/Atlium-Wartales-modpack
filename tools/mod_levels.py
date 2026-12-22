"""Levels mod: max unit level 20, equipment level cap 15, regional level caps (no-scaling mode),
level-18 perk (one extra turn per battle right after the unit's own turn).

Everything is located by name; replacements are done in place where possible (no jump fixups needed),
new code is added as separate functions (hlasm.FB) and called from one op prepended to a game function.

1) Max level 20
   - player XP / level-up / skill tree arrays / unit card: MaxLevelLock (15) -> 20 in
     st.unit.ClassProgressXP.{addXP, checkLevelUp, unserializeInit} + the ClassProgressXP init helper,
     ui.win.UnitInfo.init, ui.win.RecruitAnnounce.onResult.
     XP: the game table LevelXpValues ends at index 14 (2770, step +100 from level 7); lv_xp_value continues it
     with +XP_STEP per level: 15->16 2880, 16->17 2980, 17->18 3080, 18->19 3180, 19->20 3280
     (getXpLevel rounds up to a multiple of 20).
   - enemy groups: st.Group.getLimitUnits uses MaxLevelGroups -> 20 (all difficulties).
   - every generated group: maxLevel <= 20 and minLevel <= maxLevel (lv_limits wrapper).
2) Equipment level <= 15
   - st.Unit.makeItem: min(unit level, MaxLevelLock + 1 = 16) -> min(unit level, 15)
   - st.item.Quality.set_level: any level > 15 becomes 15 (also items already in saves).
3) No-scaling ("regional") mode: level cap by region distance difficulty
   0-1 -> 12, 2-4 -> 15, 5+ -> 18; groups of type Champions and groups with fixedAbsoluteDifficulty -> 20.
4) Perk (level >= 18, every unit): once per battle, right after the unit ends its turn it plays again:
   a turn of the same unit is inserted right after the current timeline element; when that turn starts
   (battle.Unit.checkReplay) the unit's turn is reset (movement + action). No status / AP is spent.
"""
from crashlink import core

from hlasm import FB, Label, PatchError, _mk

MAX_LEVEL = 20
ITEM_MAX = 15
PERK_LEVEL = 18
ELITE_SKILL = "Elite"  # learnable skill added by tools/respak.py (res1.pak)
NO_PERK_FLAGS = (3, 19, 23)  # unitClass props.flags: IsChampion, ArenaChampion, IsBoss
REGION_CAPS = ((1, 12), (4, 15))  # distance difficulty <= d -> cap; above the last -> HEAVY_CAP
HEAVY_CAP = 18
XP_LAST = 14   # last index of LevelXpValues in the game data
XP_STEP = 100  # extra XP per level above the table


# ---------------------------------------------------------------- helpers
def str_globals(x, s):
    """globals holding the String constant s (as emitted by the compiler)"""
    try:
        si = x.S.index(s)
    except ValueError:
        return set()
    return {c._global.value for c in x.code.constants if len(c.fields) == 2 and c.fields[0].value == si}


def prepend(x, findex, op):
    fn = x.function(findex)
    fn.insert_op(x.code, 0, op)
    if fn.assigns:
        def sh(v):
            return core.VarInt(v.value + 1) if v.value >= 1 else v
        fn.assigns = [(a[0], sh(a[1])) + tuple(sh(y) for y in a[2:]) for a in fn.assigns]


def replace_toint_after(x, findex, sname, value, log, label):
    """after each GetGlobal of String sname, replace the next ToInt with Int <value> (same dst)"""
    fn = x.function(findex)
    gl = str_globals(x, sname)
    n = 0
    for i, o in enumerate(fn.ops):
        if o.op == "GetGlobal" and o.df["global"].value in gl:
            for j in range(i + 1, min(i + 10, len(fn.ops))):
                if fn.ops[j].op == "ToInt":
                    dst = fn.ops[j].df["dst"].value
                    fn.ops[j] = _mk("Int", {"dst": dst, "ptr": x.int_index(value)})
                    n += 1
                    break
    if n == 0:
        raise PatchError("%s: %s not found" % (label, sname))
    log("levels: %s: %s -> %d (%d place(s))" % (label, sname, value, n))


def new_array(b, x, elem_t):
    """ArrayObj with 0 elements of type elem_t"""
    T_TYPE = [i for i, t in enumerate(x.code.types) if t.kind.value == 13][0]
    T_ARR = array_type(x)
    ty = b.reg(T_TYPE)
    b.emit("Type", dst=ty, ty=elem_t)
    raw = b.reg(T_ARR)
    b.call(x.fn("native std.alloc_array"), [ty, b.const_i(0)], dst=raw)
    return b.call(find_arrayobj_wrap(x), [raw], "hl.types.ArrayObj")


def find_arrayobj_wrap(x):
    """hl.types.ArrayObj alloc wrapper: f@N <none> (Array) -> hl.types.ArrayObj (from hl/types/ArrayObj.hx)"""
    if not hasattr(x, "_aowrap"):
        from crashlink import disasm
        x._aowrap = None
        for f in x.code.functions:
            h = disasm.func_header(x.code, f)
            if h.endswith("(Array) -> hl.types.ArrayObj (from hl/types/ArrayObj.hx)"):
                x._aowrap = f.findex.value
                break
        if x._aowrap is None:
            raise PatchError("ArrayObj alloc wrapper not found")
    return x._aowrap


def array_type(x):
    """the HARRAY type index used for raw arrays (named 'Array')"""
    from crashlink import disasm
    for i, t in enumerate(x.code.types):
        if t.kind.value == 12 and disasm.type_name(x.code, t) == "Array":
            return i
    return [i for i, t in enumerate(x.code.types) if t.kind.value == 12][0]


# ---------------------------------------------------------------- 1) + 2) in-place patches
def patch_player_level(x, log):
    for name in ("st.unit.ClassProgressXP.addXP", "st.unit.ClassProgressXP.checkLevelUp",
                 "st.unit.ClassProgressXP.unserializeInit", "ui.win.UnitInfo.init",
                 "ui.win.RecruitAnnounce.onResult"):
        replace_toint_after(x, x.fn(name), "MaxLevelLock", MAX_LEVEL, log, name)
    # ClassProgressXP init helper (anonymous): builds _skillTree with MaxLevelLock+1 entries
    t_cp = x.t("st.unit.ClassProgressXP")
    f_st = x.field(t_cp, "_skillTree")
    gl = str_globals(x, "MaxLevelLock")
    done = {x.fn("st.unit.ClassProgressXP.unserializeInit")}
    for f in x.code.functions:
        if f.findex.value in done:
            continue
        uses = any(o.op == "GetGlobal" and o.df["global"].value in gl for o in f.ops)
        sets = any(o.op == "SetField" and o.df["field"].value == f_st and f.regs[o.df["obj"].value].value == t_cp
                   for o in f.ops)
        if uses and sets:
            replace_toint_after(x, f.findex.value, "MaxLevelLock", MAX_LEVEL, log, "ClassProgressXP init f@%d" % f.findex.value)


def build_xp_value(x):
    """same signature as $Const.getArray(String, I32) -> F64; index > XP_LAST -> table[XP_LAST] + XP_STEP*(i - XP_LAST)"""
    ga = x.fn("$Const.getArray")
    b = FB(x, "lv_xp_value", [x.t("String"), x.t("i32")], x.t("f64"))
    last = b.const_i(XP_LAST)
    over = Label()
    b.emit("JSGt", a=1, b=last, offset=over)
    v = b.call(ga, [0, 1], "f64")
    b.emit("Ret", ret=v)
    b.mark(over)
    base = b.call(ga, [0, last], "f64")
    d = b.reg("i32")
    b.emit("Sub", dst=d, a=1, b=last)
    df = b.reg("f64")
    b.emit("ToSFloat", dst=df, src=d)
    step = b.const_f(float(XP_STEP))
    b.emit("Mul", dst=df, a=df, b=step)
    r = b.reg("f64")
    b.emit("Add", dst=r, a=base, b=df)
    b.emit("Ret", ret=r)
    return b.finish()


def patch_xp_table(x, log):
    fn = x.function(x.fn("st.unit.ClassProgressXP.getXpLevel"))
    gl = str_globals(x, "LevelXpValues")
    ga = x.fn("$Const.getArray")
    f_xp = None
    n = 0
    for i, o in enumerate(fn.ops):
        if o.op == "GetGlobal" and o.df["global"].value in gl:
            for j in range(i + 1, min(i + 4, len(fn.ops))):
                oj = fn.ops[j]
                if oj.op == "Call2" and oj.df["fun"].value == ga:
                    if f_xp is None:
                        f_xp = build_xp_value(x)
                    oj.df["fun"].value = f_xp
                    n += 1
                    break
    if n == 0:
        raise PatchError("getXpLevel: LevelXpValues read not found")
    log("levels: XP above level %d: +%d per level (lv_xp_value f@%d)" % (XP_LAST + 1, XP_STEP, f_xp))


def patch_group_max(x, log):
    fi = x.fn("st.Group.getLimitUnits")
    fn = x.function(fi)
    gl = str_globals(x, "MaxLevelGroups")
    gcd = x.fn("Game.getConstByDifficulty")
    for i, o in enumerate(fn.ops):
        if o.op == "GetGlobal" and o.df["global"].value in gl:
            for j in range(i + 1, i + 6):
                oj = fn.ops[j]
                if oj.op.startswith("Call") and oj.df["fun"].value == gcd:
                    fn.ops[j] = _mk("Float", {"dst": oj.df["dst"].value, "ptr": x.float_index(float(MAX_LEVEL))})
                    log("levels: st.Group.getLimitUnits: MaxLevelGroups -> %d" % MAX_LEVEL)
                    return
    raise PatchError("getLimitUnits: MaxLevelGroups call not found")


def patch_make_item(x, log):
    # min(level, MaxLevelLock + 1): MaxLevelLock read as ITEM_MAX - 1 -> min(level, ITEM_MAX)
    replace_toint_after(x, x.fn("st.Unit.makeItem"), "MaxLevelLock", ITEM_MAX - 1, log, "st.Unit.makeItem")


def build_clamp_item(x):
    b = FB(x, "lv_item_level", [x.t("i32")], x.t("i32"))
    lim = b.const_i(ITEM_MAX)
    ok = Label()
    b.emit("JSLte", a=0, b=lim, offset=ok)
    b.emit("Ret", ret=lim)
    b.mark(ok)
    b.emit("Ret", ret=0)
    return b.finish()


# ---------------------------------------------------------------- 1) + 3) group level limits
def build_limits(x):
    T_G = x.t("st.Group")
    T_RET = x.ret_type("st.Group.getLimitUnits")
    T_GAME, T_GS = x.t("Game"), x.t("st.GameState")
    T_OPT = x.field_type(T_GS, "options")
    T_INF = x.field_type(T_G, "inf")
    T_UNITS = x.field_type(T_INF, "units")
    T_TYPE = x.ret_type("st.Group.get_type")
    T_REG, T_PL, T_RO = x.t("st.Region"), x.t("ent.Player"), x.t("ent.Roaming")

    b = FB(x, "lv_limits", [T_G, x.t("i32"), x.t("i32")], T_RET)
    r = b.call("st.Group.getLimitUnits", [0, 1, 2], T_RET)
    cap = b.const_i(MAX_LEVEL)
    apply_, inside, handler = Label(), Label(), Label()
    exc = b.reg("dyn")
    b.emit("Trap", exc=exc, offset=handler)
    game = b.getf(0, T_G, "game")
    b.emit("JNull", reg=game, offset=inside)
    st = b.getf(game, T_GAME, "state")
    b.emit("JNull", reg=st, offset=inside)
    opt = b.getf(st, T_GS, "options")
    b.emit("JNull", reg=opt, offset=inside)
    ns = b.getf(opt, T_OPT, "noScaling")
    b.emit("JFalse", cond=ns, offset=inside)
    # quest groups with a hard-coded difficulty keep the general cap
    inf = b.getf(0, T_G, "inf")
    b.emit("JNull", reg=inf, offset=inside)
    un = b.getf(inf, T_INF, "units")
    b.emit("JNull", reg=un, offset=inside)
    fad = b.getf(un, T_UNITS, "fixedAbsoluteDifficulty")
    b.emit("JNotNull", reg=fad, offset=inside)
    # bosses (Champions) keep the general cap
    ty = b.call("st.Group.get_type", [0], T_TYPE)
    l_notype = Label()
    b.emit("JNull", reg=ty, offset=l_notype)
    tid = b.getf(ty, T_TYPE, "id")
    b.emit("JEq", a=tid, b=b.const_s("Champions"), offset=inside)
    b.mark(l_notype)
    # region: the group's roaming region, else the player's current region
    reg = b.reg(T_REG)
    b.emit("Null", dst=reg)
    ro = b.getf(0, T_G, "linkedRoaming")
    l_pl = Label()
    b.emit("JNull", reg=ro, offset=l_pl)
    a1 = b.reg(x.arg_type("ent.Roaming.getRegion", 1)); b.emit("Null", dst=a1)
    a2 = b.reg(x.arg_type("ent.Roaming.getRegion", 2)); b.emit("Null", dst=a2)
    b.call("ent.Roaming.getRegion", [ro, a1, a2], dst=reg)
    b.mark(l_pl)
    l_have = Label()
    b.emit("JNotNull", reg=reg, offset=l_have)
    pl = b.getf(st, T_GS, "player")
    b.emit("JNull", reg=pl, offset=inside)
    b.call("ent.Player.getCurrentRegion", [pl], dst=reg)
    b.emit("JNull", reg=reg, offset=inside)
    b.mark(l_have)
    d = b.getf(reg, T_REG, "difficulty")
    b.emit("JSLt", a=d, b=b.const_i(0), offset=inside)
    b.const_i(HEAVY_CAP, dst=cap)
    for dmax, c in reversed(REGION_CAPS):  # check the widest first so the narrowest wins
        lab = Label()
        b.emit("JSGt", a=d, b=b.const_i(dmax), offset=lab)
        b.const_i(c, dst=cap)
        b.mark(lab)
    b.mark(inside)
    b.emit("EndTrap", exc=exc)
    b.emit("JAlways", offset=apply_)
    b.mark(handler)
    b.const_i(MAX_LEVEL, dst=cap)
    b.mark(apply_)
    mx = b.getf(r, T_RET, "maxLevel")
    l1 = Label()
    b.emit("JSLte", a=mx, b=cap, offset=l1)
    b.setf(r, T_RET, "maxLevel", cap)
    b.mark(l1)
    mn = b.getf(r, T_RET, "minLevel")
    mx2 = b.getf(r, T_RET, "maxLevel")
    l2 = Label()
    b.emit("JSLte", a=mn, b=mx2, offset=l2)
    b.setf(r, T_RET, "minLevel", mx2)
    b.mark(l2)
    b.emit("Ret", ret=r)
    return b.finish()


def redirect_calls(x, in_fn, target_name, new_f, log):
    fn = x.function(x.fn(in_fn))
    old = x.fn(target_name)
    n = 0
    for o in fn.ops:
        if o.op.startswith("Call") and "fun" in o.df and o.df["fun"].value == old:
            o.df["fun"].value = new_f
            n += 1
    if n == 0:
        raise PatchError("%s: call to %s not found" % (in_fn, target_name))
    log("levels: %s: %d call(s) of %s -> f@%d" % (in_fn, n, target_name, new_f))


# ---------------------------------------------------------------- 4) level-18 perk
def class_global(x, name):
    """global index holding the class object of `name` (e.g. "battle.unit.$Boss")"""
    from crashlink import disasm
    for i, g in enumerate(x.code.global_types):
        if disasm.type_name(x.code, x.code.types[g.value]) == name:
            return i
    raise PatchError("class global %s not found" % name)


def build_perk(x):
    g_boss = class_global(x, "battle.unit.$Boss")
    T_U, T_B, T_ST = x.t("battle.Unit"), x.t("battle.Battle"), x.t("battle.State")
    T_GAME, T_AO = x.t("Game"), x.t("hl.types.ArrayObj")
    T_TL = x.t("battle.TimelineElement")
    G = {"battle": x.new_global(T_B), "used": x.new_global(T_AO), "pend": x.new_global(T_AO)}
    T_NI = x.arg_type("hl.types.ArrayObj.indexOf", 2)

    # lv_turn_start(unit): called at the start of a specific unit turn (battle.Unit.checkReplay)
    b = FB(x, "lv_turn_start", [T_U], x.t("void"))
    out, handler, ret = Label(), Label(), Label()
    exc = b.reg("dyn")
    b.emit("Trap", exc=exc, offset=handler)
    pend = b.reg(T_AO); b.emit("GetGlobal", dst=pend, **{"global": G["pend"]})
    b.emit("JNull", reg=pend, offset=out)
    rm = b.call("hl.types.ArrayObj.remove", [pend, 0], "bool")
    b.emit("JFalse", cond=rm, offset=out)
    b.call("battle.Unit.resetTurn", [0])
    b.mark(out)
    b.emit("EndTrap", exc=exc)
    b.mark(handler)
    v = b.reg("void")
    b.emit("Ret", ret=v)
    f_start = b.finish()

    # lv_end_turn(unit): called when a unit ends its turn (battle.Unit._endTurn)
    b = FB(x, "lv_end_turn", [T_U], x.t("void"))
    out, handler = Label(), Label()
    exc = b.reg("dyn")
    b.emit("Trap", exc=exc, offset=handler)
    bt = b.getf(0, T_U, "battle")
    b.emit("JNull", reg=bt, offset=out)
    game = b.getf(bt, T_B, "game")
    b.emit("JNull", reg=game, offset=out)
    auth = b.getf(game, T_GAME, "isAuth")
    b.emit("JFalse", cond=auth, offset=out)
    data = b.getf(0, T_U, "data")
    b.emit("JNull", reg=data, offset=out)
    # player units: only with the learnt skill "Elite" (res1.pak adds it to every skill tree at level 18);
    # other units (enemies, neutrals): automatically from level 18
    isp = b.call("st.Unit.isPlayer", [data], "bool")
    l_lvl, l_ok = Label(), Label()
    b.emit("JFalse", cond=isp, offset=l_lvl)
    has = b.call("st.Unit.hasLearntSkill", [data, b.const_s(ELITE_SKILL)], "bool")
    b.emit("JFalse", cond=has, offset=out)
    b.emit("JAlways", offset=l_ok)
    b.mark(l_lvl)
    # never for bosses, champions and unique units: class flags IsChampion / ArenaChampion / IsBoss,
    # or a battle.unit.Boss (scripted boss) instance
    for flag in NO_PERK_FLAGS:
        hf = b.call("st.Unit.hasFlag", [data, b.const_i(flag)], "bool")
        b.emit("JTrue", cond=hf, offset=out)
    bossc = b.reg(x.code.global_types[g_boss].value)
    b.emit("GetGlobal", dst=bossc, **{"global": g_boss})
    isb = b.call("hl.BaseType.downcast", [bossc, 0], "dyn")
    b.emit("JNotNull", reg=isb, offset=out)
    lvl = b.call("st.Unit.get_level", [data], "i32")
    b.emit("JSLt", a=lvl, b=b.const_i(PERK_LEVEL), offset=out)
    b.mark(l_ok)
    alive = b.call("battle.Unit.isAlive", [0], "bool")
    b.emit("JFalse", cond=alive, offset=out)
    # per-battle bookkeeping
    gb = b.reg(T_B); b.emit("GetGlobal", dst=gb, **{"global": G["battle"]})
    l_same = Label()
    b.emit("JEq", a=gb, b=bt, offset=l_same)
    b.emit("SetGlobal", src=bt, **{"global": G["battle"]})
    a = new_array(b, x, T_U); b.emit("SetGlobal", src=a, **{"global": G["used"]})
    a = new_array(b, x, T_U); b.emit("SetGlobal", src=a, **{"global": G["pend"]})
    b.mark(l_same)
    used = b.reg(T_AO); b.emit("GetGlobal", dst=used, **{"global": G["used"]})
    nul = b.reg(T_NI); b.emit("Null", dst=nul)
    k = b.call("hl.types.ArrayObj.indexOf", [used, 0, nul], "i32")
    b.emit("JSGte", a=k, b=b.const_i(0), offset=out)
    # current round timeline: element 0 = the turn being ended
    st = b.getf(bt, T_B, "state")
    b.emit("JNull", reg=st, offset=out)
    tls = b.getf(st, T_ST, "timelines")
    b.emit("JNull", reg=tls, offset=out)
    n = b.getf(tls, T_AO, "length")
    b.emit("JSLte", a=n, b=b.const_i(0), offset=out)
    cd = b.call("hl.types.ArrayObj.getDyn", [tls, b.const_i(0)], "dyn")
    cur = b.reg(T_AO); b.emit("SafeCast", dst=cur, src=cd)
    b.emit("JNull", reg=cur, offset=out)
    m = b.getf(cur, T_AO, "length")
    b.emit("JSLte", a=m, b=b.const_i(0), offset=out)
    ed = b.call("hl.types.ArrayObj.getDyn", [cur, b.const_i(0)], "dyn")
    e0 = b.reg(T_TL); b.emit("SafeCast", dst=e0, src=ed)
    b.emit("JNull", reg=e0, offset=out)
    ei = b.reg("i32"); b.emit("EnumIndex", dst=ei, value=e0)
    el = b.reg(T_TL)
    l_ai, l_ins = Label(), Label()
    b.emit("JEq", a=ei, b=b.const_i(1), offset=l_ai)
    b.emit("MakeEnum", dst=el, construct=5, args=[0])   # TimelineElement: player unit turn
    b.emit("JAlways", offset=l_ins)
    b.mark(l_ai)
    b.emit("MakeEnum", dst=el, construct=1, args=[0])   # TimelineElement: AI unit turn
    b.mark(l_ins)
    b.call("hl.types.ArrayObj.push", [used, 0], "i32")
    b.call("hl.types.ArrayObj.insert", [cur, b.const_i(1), el])
    pend = b.reg(T_AO); b.emit("GetGlobal", dst=pend, **{"global": G["pend"]})
    b.call("hl.types.ArrayObj.push", [pend, 0], "i32")
    b.call("battle.Battle.netUpdateTimeline", [bt])
    b.mark(out)
    b.emit("EndTrap", exc=exc)
    b.mark(handler)
    v = b.reg("void")
    b.emit("Ret", ret=v)
    f_end = b.finish()
    return f_start, f_end


# ---------------------------------------------------------------- entry
def apply(x, log=print, levels=True, perk=True):
    if levels:
        apply_levels(x, log)
    if perk:
        apply_perk(x, log)


def apply_levels(x, log=print):
    # 1) max level 20
    patch_player_level(x, log)
    patch_xp_table(x, log)
    patch_group_max(x, log)
    # 2) equipment <= 15
    patch_make_item(x, log)
    f_clamp = build_clamp_item(x)
    prepend(x, x.fn("st.item.Quality.set_level"), _mk("Call1", {"dst": 1, "fun": f_clamp, "arg0": 1}))
    log("levels: st.item.Quality.set_level clamps to %d (f@%d)" % (ITEM_MAX, f_clamp))
    # 1) + 3) group limits
    f_lim = build_limits(x)
    redirect_calls(x, "st.Group.chooseDefaultSetup", "st.Group.getLimitUnits", f_lim, log)


def apply_perk(x, log=print):
    # 4) perk
    f_start, f_end = build_perk(x)
    v_end = x.function(x.fn("battle.Unit._endTurn"))
    prepend(x, x.fn("battle.Unit._endTurn"), _mk("Call1", {"dst": _void_reg(x, v_end), "fun": f_end, "arg0": 0}))
    v_cr = x.function(x.fn("battle.Unit.checkReplay"))
    prepend(x, x.fn("battle.Unit.checkReplay"), _mk("Call1", {"dst": _void_reg(x, v_cr), "fun": f_start, "arg0": 0}))
    log("levels: perk lv_end_turn f@%d -> battle.Unit._endTurn, lv_turn_start f@%d -> battle.Unit.checkReplay"
        % (f_end, f_start))


def _void_reg(x, fn):
    tv = x.t("void")
    for i, r in enumerate(fn.regs):
        if r.value == tv:
            return i
    fn.regs.append(core.tIndex(tv))
    return len(fn.regs) - 1
