"""Shops mod: merchants and outpost peddlers.

1) x MULT (mods.ini shops_multiply, default 4) quantity for every generated stack that is not equipment: only items whose runtime class is exactly
   st.Item (materials, trade goods, food ingredients...) or st.item.Consumable are multiplied;
   Weapon / Armor / Helmet / Tool / Pattern / specials keep the original count.
   - merchants: ent.p.ElementInventory.baseRefill, the `count * multi` of a freshly generated slot
     (the per-day partial regen is capped by that stored count, so the cap is x4 too);
   - outpost / caravan peddlers: ent.p.ElementInventory.peddlerRefill, the three `Int(min + rnd*(max-min))`
     (5 items from PeddlerItems + 3 items per own region / region linked by a trade route).
2) Full restock on each new in-game day (day index = int(state.time / DayDuration)):
   - get(): `this.checked` is read through sh_checked() = checked && !dayChanged, so the refill runs;
   - baseRefill(): the "signature unchanged" `Bool full = false` becomes full = dayChanged, and lastRegen is
     also updated after a full refill (sh_gate);
   - peddlerRefill() always regenerates everything and stores lastRegen itself.
   Only stationary shops are touched (user's rule 2026-12-20: shops of towns, taverns, arenas, castles,
   outposts, trade posts): items.type == Trade or elementType 2 (peddler), AND the element is not linked to a
   roaming group on the world map (Element.get_linkedRoaming == null: caravans ent.roaming.Caravan and the
   Merchants / WeaponsMerchants / Salesmen groups keep the game's goods - robbing them must not be a cheat).
   Everything else keeps the original behaviour: loot chests, and world-map resource spots (iron/wood/
   fishing... items.type Gather, they have items.refill too - the first version used "items.refill set or an
   npc" and multiplied them).
All new code runs under Trap: on any error the original value is used.
"""
from crashlink import core

from hlasm import FB, Label, PatchError, _mk

MULT = 4
ITEMS_TRADE = 1  # data.cdb element@items.type: Search,Trade,Steal,Gather,ActivityGather,...
EI = "ent.p.ElementInventory"


def _types(x):
    T = {}
    T["ei"] = x.t(EI)
    T["inf"] = x.ret_type(EI + ".getInf")
    T["items"] = x.field_type(T["inf"], "items")
    T["props"] = x.field_type(T["inf"], "props")
    T["game"] = x.field_type(T["ei"], "game")
    T["gs"] = x.field_type(T["game"], "state")
    T["const"] = x.ret_type("$Const.getConst")
    T["item"] = x.t("st.Item")
    T["cons"] = x.t("st.item.Consumable")
    T["type"] = [i for i, t in enumerate(x.code.types) if t.kind.value == 13][0]
    return T


def build_is_shop(x, T):
    b = FB(x, "sh_is_shop", [T["ei"]], x.t("bool"))
    yes, no = Label(), Label()
    b.emit("JNull", reg=0, offset=no)
    inf = b.call(EI + ".getInf", [0], T["inf"])
    b.emit("JNull", reg=inf, offset=no)
    items = b.getf(inf, T["inf"], "items")
    skip = Label()
    b.emit("JNull", reg=items, offset=skip)
    ty = b.getf(items, T["items"], "type")   # element items.type: 1 = Trade (merchant)
    b.emit("JEq", a=ty, b=b.const_i(ITEMS_TRADE), offset=yes)
    b.mark(skip)
    props = b.getf(inf, T["inf"], "props")
    b.emit("JNull", reg=props, offset=no)
    et = b.getf(props, T["props"], "elementType")
    b.emit("JNull", reg=et, offset=no)
    ei = b.reg("i32")
    b.emit("SafeCast", dst=ei, src=et)
    two = b.const_i(2)
    b.emit("JEq", a=ei, b=two, offset=yes)
    b.mark(no)
    f = b.reg("bool")
    b.emit("Bool", dst=f, value=False)
    b.emit("Ret", ret=f)
    b.mark(yes)
    # a merchant met on the world map belongs to a roaming group (caravan, Merchants / WeaponsMerchants /
    # Salesmen): Element.linkedRoaming != null -> not a shop (user 2026-12-20: robbing caravans must stay as in the game)
    elt = b.getf(0, T["ei"], "elt")
    stay, roaming = Label(), Label()
    b.emit("JNull", reg=elt, offset=stay)
    ro = b.call("ent.p.Element.get_linkedRoaming", [elt], x.ret_type("ent.p.Element.get_linkedRoaming"))
    b.emit("JNotNull", reg=ro, offset=roaming)   # forward jump (a backward one needs an OLabel)
    b.mark(stay)
    t = b.reg("bool")
    b.emit("Bool", dst=t, value=True)
    b.emit("Ret", ret=t)
    b.mark(roaming)
    f2 = b.reg("bool")
    b.emit("Bool", dst=f2, value=False)
    b.emit("Ret", ret=f2)
    return b.finish()


def build_day_changed(x, T, f_shop):
    """true when the inventory is a shop, lastRegen != 0 and int(time/Day) > int(lastRegen/Day)"""
    b = FB(x, "sh_day_changed", [T["ei"]], x.t("bool"))
    res = b.reg("bool")
    b.emit("Bool", dst=res, value=False)
    exc = b.reg("dyn")
    handler, end, yes = Label(), Label(), Label()
    b.emit("Trap", exc=exc, offset=handler)
    s = b.call(f_shop, [0], "bool")
    b.emit("JFalse", cond=s, offset=end)
    lr = b.getf(0, T["ei"], "lastRegen")
    z = b.const_f(0.0)
    b.emit("JEq", a=lr, b=z, offset=end)
    g = b.getf(0, T["ei"], "game")
    b.emit("JNull", reg=g, offset=end)
    st = b.getf(g, T["game"], "state")
    b.emit("JNull", reg=st, offset=end)
    tm = b.getf(st, T["gs"], "time")
    c = b.call("$Const.getConst", [b.const_s("DayDuration")], T["const"])
    b.emit("JNull", reg=c, offset=end)
    v = b.getf(c, T["const"], "value")
    b.emit("JNull", reg=v, offset=end)
    d = b.reg("f64")
    b.emit("SafeCast", dst=d, src=v)
    b.emit("JSLte", a=d, b=z, offset=end)
    q1 = b.reg("f64")
    b.emit("SDiv", dst=q1, a=tm, b=d)
    i1 = b.reg("i32")
    b.emit("ToInt", dst=i1, src=q1)
    q2 = b.reg("f64")
    b.emit("SDiv", dst=q2, a=lr, b=d)
    i2 = b.reg("i32")
    b.emit("ToInt", dst=i2, src=q2)
    b.emit("JSGt", a=i1, b=i2, offset=yes)
    b.emit("JAlways", offset=end)
    b.mark(yes)
    b.emit("Bool", dst=res, value=True)
    b.mark(end)
    b.emit("EndTrap", exc=exc)
    b.emit("Ret", ret=res)
    b.mark(handler)
    f = b.reg("bool")
    b.emit("Bool", dst=f, value=False)
    b.emit("Ret", ret=f)
    return b.finish()


def build_checked(x, T, f_day):
    """get(): `checked` replaced by checked && !dayChanged"""
    b = FB(x, "sh_checked", [T["ei"]], x.t("bool"))
    c = b.getf(0, T["ei"], "checked")
    out = Label()
    b.emit("JFalse", cond=c, offset=out)
    d = b.call(f_day, [0], "bool")
    b.emit("JFalse", cond=d, offset=out)
    b.emit("Bool", dst=c, value=False)
    b.mark(out)
    b.emit("Ret", ret=c)
    return b.finish()


def build_gate(x):
    """baseRefill end: `Int r = 0; if r >= et skip set lastRegen` -> r = full ? et - 1 : 0"""
    b = FB(x, "sh_gate", [x.t("i32"), x.t("bool")], x.t("i32"))
    zero = b.const_i(0)
    lab = Label()
    b.emit("JFalse", cond=1, offset=lab)
    one = b.const_i(1)
    r = b.reg("i32")
    b.emit("Sub", dst=r, a=0, b=one)
    b.emit("Ret", ret=r)
    b.mark(lab)
    b.emit("Ret", ret=zero)
    return b.finish()


def build_mult(x, T, f_shop, mult):
    """n * mult when the inventory is a shop and item's class is exactly st.Item or st.item.Consumable"""
    b = FB(x, "sh_mult", [T["ei"], T["item"], x.t("i32")], x.t("i32"))
    exc = b.reg("dyn")
    handler, plain, mul = Label(), Label(), Label()
    b.emit("Trap", exc=exc, offset=handler)
    b.emit("JNull", reg=1, offset=plain)
    s = b.call(f_shop, [0], "bool")
    b.emit("JFalse", cond=s, offset=plain)
    t = b.reg(T["type"])
    b.emit("GetType", dst=t, src=1)
    t1 = b.reg(T["type"])
    b.emit("Type", dst=t1, ty=T["item"])
    b.emit("JEq", a=t, b=t1, offset=mul)
    b.emit("Type", dst=t1, ty=T["cons"])
    b.emit("JEq", a=t, b=t1, offset=mul)
    b.emit("JAlways", offset=plain)
    b.mark(mul)
    k = b.const_i(mult)
    r = b.reg("i32")
    b.emit("Mul", dst=r, a=2, b=k)
    b.emit("EndTrap", exc=exc)
    b.emit("Ret", ret=r)
    b.mark(plain)
    b.emit("EndTrap", exc=exc)
    b.emit("Ret", ret=2)
    b.mark(handler)
    b.emit("Ret", ret=2)
    return b.finish()


def build_mult_gen(x, T, f_mult, t_gen):
    """baseRefill: gen.count * multi -> sh_mult(inv, gen.k, gen.count * multi)"""
    b = FB(x, "sh_mult_gen", [T["ei"], t_gen, x.t("i32"), x.t("i32")], x.t("i32"))
    n = b.reg("i32")
    b.emit("Mul", dst=n, a=2, b=3)
    out = Label()
    b.emit("JNull", reg=1, offset=out)
    k = b.getf(1, t_gen, "k")
    if b.regs[k] != T["item"]:
        raise PatchError("generated slot .k is not st.Item")
    b.call(f_mult, [0, k, n], "i32", dst=n)
    b.mark(out)
    b.emit("Ret", ret=n)
    return b.finish()


def build_mult_f(x, T, f_mult, t_f):
    """peddlerRefill: Int(min + rnd*(max-min)) -> sh_mult(inv, item, that)"""
    b = FB(x, "sh_mult_f", [T["ei"], T["item"], t_f], x.t("i32"))
    n = b.reg("i32")
    b.emit("ToInt", dst=n, src=2)
    b.call(f_mult, [0, 1, n], "i32", dst=n)
    b.emit("Ret", ret=n)
    return b.finish()


# ---------------------------------------------------------------- patch points
def _v(o, k):
    return o.df[k].value


def patch_base_refill(x, T, f_day, f_gate, f_mult, log, mult=MULT):
    fn = x.function(x.fn(EI + ".baseRefill"))
    ops = fn.ops
    f_sig = x.field(T["ei"], "signature")
    f_lr = x.field(T["ei"], "lastRegen")
    f_cnt = None
    # (a) full flag: GetThis sig; JEq -> Bool full=False ; JAlways ; Bool full=True
    i_false = None
    for i in range(min(25, len(ops) - 4)):
        if ops[i].op == "GetThis" and _v(ops[i], "field") == f_sig and ops[i + 1].op == "JEq":
            a, bb, c = ops[i + 2], ops[i + 3], ops[i + 4]
            if a.op == "Bool" and bb.op == "JAlways" and c.op == "Bool" and _v(a, "dst") == _v(c, "dst") \
                    and a.df["value"].value and not c.df["value"].value:
                i_false = i + 4
            break
    if i_false is None:
        raise PatchError("baseRefill: full flag not found")
    full = _v(ops[i_false], "dst")
    ops[i_false] = _mk("Call1", {"dst": full, "fun": f_day, "arg0": 0})
    # (b) count * multi right after makeItem
    i_mul = None
    for i in range(len(ops) - 2):
        o, p, q = ops[i], ops[i + 1], ops[i + 2]
        if o.op == "Field" and p.op == "Mul" and q.op == "SetField" and _v(p, "dst") == _v(o, "dst") \
                and _v(p, "a") == _v(o, "dst") and _v(q, "src") == _v(p, "dst") and _v(q, "obj") == _v(o, "obj") \
                and _v(q, "field") == _v(o, "field"):
            t_gen = fn.regs[_v(o, "obj")].value
            if x.S[x.code.types[t_gen].definition.fields[_v(o, "field")].name.value] == "count":
                i_mul = i + 1
                gen = _v(o, "obj")
                break
    if i_mul is None:
        raise PatchError("baseRefill: count * multi not found")
    f_mg = build_mult_gen(x, T, f_mult, t_gen)
    p = ops[i_mul]
    ops[i_mul] = _mk("Call4", {"dst": _v(p, "dst"), "fun": f_mg, "arg0": 0, "arg1": gen,
                               "arg2": _v(p, "a"), "arg3": _v(p, "b")})
    # (c) lastRegen gate: GetThis lastRegen; Float; JEq; Int r=0; JSGte r >= arg1
    i_gate = None
    for i in range(len(ops) - 4):
        if ops[i].op == "GetThis" and _v(ops[i], "field") == f_lr and ops[i + 1].op == "Float" \
                and ops[i + 2].op == "JEq" and ops[i + 3].op == "Int" and ops[i + 4].op == "JSGte" \
                and _v(ops[i + 4], "a") == _v(ops[i + 3], "dst") and _v(ops[i + 4], "b") == 1:
            i_gate = i + 3
    if i_gate is None:
        raise PatchError("baseRefill: lastRegen gate not found")
    ops[i_gate] = _mk("Call2", {"dst": _v(ops[i_gate], "dst"), "fun": f_gate, "arg0": 1, "arg1": full})
    log("shops: baseRefill patched (full@%d, x%d@%d, lastRegen gate@%d)" % (i_false, mult, i_mul, i_gate))


def patch_get(x, T, f_checked, log):
    fn = x.function(x.fn(EI + ".get"))
    fc = x.field(T["ei"], "checked")
    n = 0
    for i, o in enumerate(fn.ops):
        if o.op == "GetThis" and _v(o, "field") == fc and i + 1 < len(fn.ops) and fn.ops[i + 1].op == "JFalse":
            fn.ops[i] = _mk("Call1", {"dst": _v(o, "dst"), "fun": f_checked, "arg0": 0})
            n += 1
    if n != 1:
        raise PatchError("get: checked read found %d times" % n)
    log("shops: get() restocks on a new day")


def patch_peddler(x, T, f_mult, log, mult=MULT):
    fn = x.function(x.fn(EI + ".peddlerRefill"))
    ops = fn.ops
    cache = {}
    n = 0
    for i in range(1, len(ops) - 1):
        o, prev, nxt = ops[i], ops[i - 1], ops[i + 1]
        if o.op == "ToInt" and prev.op == "SetField" and nxt.op == "SetField" and _v(nxt, "src") == _v(o, "dst") \
                and _v(nxt, "obj") == _v(prev, "obj"):
            item = _v(prev, "src")
            if fn.regs[item].value != T["item"]:
                continue
            t_f = fn.regs[_v(o, "src")].value
            if t_f not in cache:
                cache[t_f] = build_mult_f(x, T, f_mult, t_f)
            ops[i] = _mk("Call3", {"dst": _v(o, "dst"), "fun": cache[t_f], "arg0": 0, "arg1": item,
                                   "arg2": _v(o, "src")})
            n += 1
    if n == 0:
        raise PatchError("peddlerRefill: count generation not found")
    log("shops: peddlerRefill x%d (%d place(s))" % (mult, n))


def apply(x, log=print, mult=MULT):
    mult = max(1, int(mult))
    T = _types(x)
    f_shop = build_is_shop(x, T)
    f_day = build_day_changed(x, T, f_shop)
    f_checked = build_checked(x, T, f_day)
    f_gate = build_gate(x)
    f_mult = build_mult(x, T, f_shop, mult)
    patch_base_refill(x, T, f_day, f_gate, f_mult, log, mult)
    patch_get(x, T, f_checked, log)
    patch_peddler(x, T, f_mult, log, mult)
