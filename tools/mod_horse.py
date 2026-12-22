"""Mod 6 (horse18): level-18 horse skill "TirelessSteed" - every horse with the learnt skill lowers the troop's
fatigue gain by 5 % of the ALREADY reduced value (user's design 2026-12-20), total reduction at most 99 %.

The game (st.player.Simulation.getTirednessScale, used for movement on the map and by the battle debrief):
    factor = 1 - sum(global bonuses "Tiredness") / 100 - cooks
    scale  = GlobalTiredDifficulty * max(factor, TirednessMinFactor = 0.1)     -> the game itself caps at 90 %
The last op (Mul difficulty * clamped factor) is replaced in place by a call of ho_tired_scale:
    n      = units in state.players[*].allUnits with hasLearntSkill("TirelessSteed")
    horses = per_horse * n                              (share the horses take off; per_horse = mods.ini
                                                         per_horse_less_tired / 100, default 10 %)
    factor = max(clamped factor * (1 - horses), 0.01)   (n = 0 -> unchanged, the game value)
    scale  = difficulty * factor
Example (5 % per horse): an action worth 50 is reduced by the game (90 %) to 5; 4 horses take 20 % of that -> 4.
Fatigue is a double (F64, 0 = rested, 1 = exhausted), so no rounding is involved.
The skill line itself (data) is registered in respak.SKILLS_BY_MOD["horse18"] (level-18 template of the levels mod).
"""
from hlasm import FB, Label, PatchError, _mk

SKILL = "TirelessSteed"
PER_HORSE_DEFAULT = 10  # percent, mods.ini per_horse_less_tired
MIN_FACTOR = 0.01  # 99 % reduction at most


def build_scale(x, per_horse):
    T_SIM, T_GAME, T_GS = x.t("st.player.Simulation"), x.t("Game"), x.t("st.GameState")
    T_AO, T_BP, T_U = x.t("hl.types.ArrayObj"), x.t("ent.BasePlayer"), x.t("st.Unit")
    T_PROXY = x.field_type(T_GS, "players")
    b = FB(x, "ho_tired_scale", [T_SIM, x.t("f64"), x.t("f64")], x.t("f64"))
    cnt = b.const_i(0)
    out, handler = Label(), Label()
    exc = b.reg("dyn")
    b.emit("Trap", exc=exc, offset=handler)
    game = b.getf(0, T_SIM, "game")
    b.emit("JNull", reg=game, offset=out)
    st = b.getf(game, T_GAME, "state")
    b.emit("JNull", reg=st, offset=out)
    pr = b.getf(st, T_GS, "players")
    b.emit("JNull", reg=pr, offset=out)
    pa = b.getf(pr, T_PROXY, "array")
    pl = b.reg(T_AO)
    b.emit("SafeCast", dst=pl, src=pa)
    b.emit("JNull", reg=pl, offset=out)
    sname = b.const_s(SKILL)
    one = b.const_i(1)
    i = b.const_i(0)
    l_pl, l_un = Label(), Label()
    b.mark(l_pl, loop=True)
    n = b.getf(pl, T_AO, "length")
    b.emit("JSGte", a=i, b=n, offset=out)
    pd = b.call("hl.types.ArrayObj.getDyn", [pl, i], "dyn")
    b.emit("Add", dst=i, a=i, b=one)
    p = b.reg(T_BP)
    b.emit("SafeCast", dst=p, src=pd)
    b.emit("JNull", reg=p, offset=l_pl)
    units = b.getf(p, T_BP, "allUnits")
    b.emit("JNull", reg=units, offset=l_pl)
    j = b.const_i(0)
    b.mark(l_un, loop=True)
    m = b.getf(units, T_AO, "length")
    b.emit("JSGte", a=j, b=m, offset=l_pl)
    ud = b.call("hl.types.ArrayObj.getDyn", [units, j], "dyn")
    b.emit("Add", dst=j, a=j, b=one)
    u = b.reg(T_U)
    b.emit("SafeCast", dst=u, src=ud)
    b.emit("JNull", reg=u, offset=l_un)
    has = b.call("st.Unit.hasLearntSkill", [u, sname], "bool")
    b.emit("JFalse", cond=has, offset=l_un)
    b.emit("Add", dst=cnt, a=cnt, b=one)
    b.emit("JAlways", offset=l_un)
    b.mark(out)
    b.emit("EndTrap", exc=exc)
    b.mark(handler)
    # horses = per_horse * cnt; factor = max(f * (1 - horses), min(MIN_FACTOR, f)); cnt <= 0 -> f
    r = b.reg("f64")
    b.emit("Mov", dst=r, src=2)
    l_ret = Label()
    b.emit("JSLte", a=cnt, b=b.const_i(0), offset=l_ret)
    horses = b.reg("f64")
    b.emit("ToSFloat", dst=horses, src=cnt)
    b.emit("Mul", dst=horses, a=horses, b=b.const_f(per_horse))   # horses = per_horse * n
    keep = b.const_f(1.0)
    b.emit("Sub", dst=keep, a=keep, b=horses)                    # keep = 1 - horses
    b.emit("Mul", dst=r, a=2, b=keep)                            # r = f * keep
    lo = b.const_f(MIN_FACTOR)
    l1, l2 = Label(), Label()
    b.emit("JNotLt", a=2, b=lo, offset=l1)   # f < lo (cannot happen with the game cap 0.1) -> lo = f
    b.emit("Mov", dst=lo, src=2)
    b.mark(l1)
    b.emit("JNotLt", a=r, b=lo, offset=l2)   # r = max(r, lo)
    b.emit("Mov", dst=r, src=lo)
    b.mark(l2)
    b.mark(l_ret)
    res = b.reg("f64")
    b.emit("Mul", dst=res, a=1, b=r)
    b.emit("Ret", ret=res)
    return b.finish()


def apply(x, per_horse_pct=PER_HORSE_DEFAULT, log=print):
    """per_horse_pct: mods.ini per_horse_less_tired (percent, patch.parse_pct)"""
    fi = x.fn("st.player.Simulation.getTirednessScale")
    fn = x.function(fi)
    if fn is None:
        raise PatchError("st.player.Simulation.getTirednessScale not found")
    gcd = x.fn("Game.getConstByDifficulty")
    ops = fn.ops
    k = max((i for i, o in enumerate(ops) if o.op == "Ret"), default=None)
    if k is None or k == 0 or ops[k - 1].op != "Mul" or ops[k - 1].df["dst"].value != ops[k].df["ret"].value:
        raise PatchError("getTirednessScale: final Mul before Ret not found")
    mul = ops[k - 1]
    a, bb = mul.df["a"].value, mul.df["b"].value
    diff_regs = {o.df["dst"].value for o in ops if o.op.startswith("Call") and "fun" in o.df and o.df["fun"].value == gcd}
    if a in diff_regs and bb not in diff_regs:
        diff, fac = a, bb
    elif bb in diff_regs and a not in diff_regs:
        diff, fac = bb, a
    else:
        raise PatchError("getTirednessScale: GlobalTiredDifficulty operand not identified")
    tf = x.t("f64")
    if fn.regs[diff].value != tf or fn.regs[fac].value != tf:
        raise PatchError("getTirednessScale: unexpected register types")
    f_new = build_scale(x, per_horse_pct / 100.0)
    ops[k - 1] = _mk("Call3", {"dst": mul.df["dst"].value, "fun": f_new, "arg0": 0, "arg1": diff, "arg2": fac})
    log("horse18: getTirednessScale f@%d: x(1 - %g%% per horse with %s), min factor %.2f (ho_tired_scale f@%d)"
        % (fi, per_horse_pct, SKILL, MIN_FACTOR, f_new))
