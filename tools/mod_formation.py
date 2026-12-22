"""Mod 9 (mods.ini formation): the troop's units take the battle start places in the order of the companions list.

The game (checked 2026-12-21): battle.Gen.selectUnitSlots makes one slot per own unit (meUnits, isRanged for
bow/crossbow) plus empty slots (createEmptySlot: unit = player = null; units * settings.extraSlots, at most 10
more) so the player can move units before the fight, and SHUFFLES them (Gen.hx:1766). stepAddMeleeSlots /
stepAddRangedSlots / stepAlignSlots (or the map's spawn polygons, generateBattleSpawnFromPolys) give the slots
x/y; battle.Gen.spawnUnitAndSlots creates every unit on its slot and an empty UnitSlot for each empty one
(gridSlots: Virtual[isLeader, isRanged, minFriendDist, player, unit, x, y]).

This mod keeps the game's places (user 2026-12-21: "let the game prepare the positions, then put my units on them
by the new rule") and only re-deals them. lf_arrange(gen) is prepended to spawnUnitAndSlots:
  - own places = gridSlots that are empty or hold a unit with an owner (a player); enemies / neutrals / allied
    NPCs keep theirs;
  - islands: own places linked by chains of neighbours whose centres are not farther than formation_link_cells
    (mods.ini, default 8) battle cells ($Game.inst.battle.grid.cellSize). Measured in a real battle 2026-12-21
    (last_formation.txt): the game puts neighbouring own places 5.0-7.1 cells apart (minFriendDist 2..3.5 world
    units), so 6 cells split one visible group into 12 islands; 8 cells (4 units) chosen by the user (1.21/1.22
    used 4 cells and found no island; 1.23 2 x the median distance; 1.24/1.25 6); if every place is alone the game's placement
    stays. Every battle writes _autobattle_mod/last_formation.txt (places, cell size, neighbour distances,
    islands, result) to check the rule against the real maps;
  - islands are filled one after the other from the biggest (most places) to the smallest; equal ones in the
    order the game made them (the game's order is already random) - user's rule 2026-12-21;
  - the island centre is the centre of its graph (user 2026-12-21): links = places <= link distance apart,
    weighted by their distance, shortest paths by Floyd-Warshall; the centre is the member whose longest
    shortest path to another member is the smallest (the centroid of an irregular island may lie aside or in
    empty space);
  - inside a round island the places are taken as a spiral from that centre: first the centre, then each time
    the free place with the smallest dist(previous) + 0.3 * path(centre);
    an elongated island (2x2 covariance: biggest eigenvalue > ELONGATED (4) x the smallest, i.e. about twice as
    long as wide - user 2026-12-21) is filled from one end to the other: start at the place farthest from the
    centroid, then always the nearest free place;
  - units are sorted by their position in the companions panel, owner.uiPrefs.orderedUnits (1.19-1.28 used
    owner.allUnits - a different, internal order: a rider 7th in the panel was 24th there, after the animals;
    seen in game 2026-12-21); units missing there come after, in allUnits order; unit k (with its battle.Player)
    goes to place k, the remaining places become empty (unit = player = null, as the game's empty slots).
Everything runs under a Trap: on any error the game's placement stays.
"""
from crashlink import core

from i18n import MOD_FOLDER

from hlasm import FB, Label, PatchError, _mk

CENTER_WEIGHT = 0.3
LINK_CELLS = 8  # mods.ini formation_link_cells: places with centres <= this many battle cells apart are neighbours
#                (cell 0.5 -> 8 cells = 4 world units between centres, user 2026-12-21; compared with +0.05 cell slack)
ELONGATED = 4.0  # variance along / across the main axis above this (aspect > 2) -> fill end to end


def _types(x):
    T = {}
    T["gen"] = x.t("battle.Gen")
    f = x.function(x.fn("battle.Gen.spawnUnitAndSlots"))
    T["slot"] = None
    for o in f.ops:
        if o.op != "Field":
            continue
        t = f.regs[o.df["obj"].value].value
        d = x.code.types[t].definition
        if isinstance(d, core.Virtual) and o.df["field"].value < len(d.fields) \
                and x.S[d.fields[o.df["field"].value].name.value] == "unit":
            T["slot"] = t
            break
    if T["slot"] is None:
        raise PatchError("spawnUnitAndSlots: slot type not found")
    sel = x.function(x.fn("battle.Gen.selectUnitSlots"))
    alloc = x.fn("native std.alloc_array")
    T["arr"] = T["tytype"] = None
    for o in sel.ops:
        if o.op == "Call2" and o.df["fun"].value == alloc:
            T["arr"] = sel.regs[o.df["dst"].value].value
            T["tytype"] = sel.regs[o.df["arg0"].value].value
            break
    if T["arr"] is None:
        raise PatchError("selectUnitSlots: alloc_array not found")
    cts = x.function(x.fn("battle.Gen.cellToSlotPos"))
    g = next((o for o in cts.ops if o.op == "GetGlobal"), None)
    if g is None:
        raise PatchError("cellToSlotPos: $Game global not found")
    T["g_game"] = g.df["global"].value
    T["t_gameclass"] = cts.regs[g.df["dst"].value].value
    T["game"] = x.t("Game")
    T["battle"] = x.t("battle.Battle")
    T["grid"] = x.t("battle.Grid")
    T["ao"] = x.t("hl.types.ArrayObj")
    T["unit"] = x.t("st.Unit")
    T["bp"] = x.t("ent.BasePlayer")
    T["player"] = x.field_type(T["slot"], "player")
    T["uiprefs"] = x.field_type(T["bp"], "uiPrefs")
    return T


class Loop:
    """for (i = start; i < end; i++) with labels; `cont` = next iteration, `brk` = after the loop"""

    def __init__(self, b, start, end):
        self.b = b
        self.i = b.reg("i32")
        b.emit("Mov", dst=self.i, src=start)
        self.top, self.cont, self.brk = Label(), Label(), Label()
        self.end = end
        b.mark(self.top, loop=True)
        b.emit("JSGte", a=self.i, b=end, offset=self.brk)

    def close(self):
        b = self.b
        b.mark(self.cont)
        b.emit("Incr", dst=self.i)
        b.emit("JAlways", offset=self.top)
        b.mark(self.brk)


def build_arrange(x, T, link_cells=LINK_CELLS):
    b = FB(x, "lf_arrange", [T["gen"]], x.t("void"))
    S, U, P = T["slot"], T["unit"], T["player"]
    I32, F64 = x.t("i32"), x.t("f64")
    exc = b.reg("dyn")
    handler, out = Label(), Label()
    b.emit("Trap", exc=exc, offset=handler)
    msg = b.const_s("formation (mod 9) - last battle\n")
    done = b.reg("bool"); b.emit("Bool", dst=done, value=False)

    def say(*parts):
        acc = None
        for p_ in parts:
            r_ = b.const_s(p_) if isinstance(p_, str) else p_
            acc = r_ if acc is None else b.s_add(acc, r_)
        b.emit("Mov", dst=msg, src=b.s_add(msg, acc))

    slots = b.getf(0, T["gen"], "gridSlots")
    b.emit("JNull", reg=slots, offset=out)
    n = b.getf(slots, T["ao"], "length")
    zero, one = b.const_i(0), b.const_i(1)

    def alloc(elem):
        ty = b.reg(T["tytype"])
        b.emit("Type", dst=ty, ty=elem)
        a = b.reg(T["arr"])
        b.call("native std.alloc_array", [ty, n], dst=a)
        return a

    aS, aU, aP, aO = alloc(S), alloc(U), alloc(P), alloc(S)
    lab, cnt, used = alloc(I32), alloc(I32), alloc(I32)
    np_, m = b.const_i(0), b.const_i(0)

    # ---- threshold^2 = (ISLAND_CELLS * cellSize)^2
    cs = b.const_f(1.0)
    l_cs = Label()
    gc = b.reg(T["t_gameclass"])
    b.emit("GetGlobal", dst=gc, **{"global": T["g_game"]})
    b.emit("JNull", reg=gc, offset=l_cs)
    gi = b.getf(gc, T["t_gameclass"], "inst")
    b.emit("JNull", reg=gi, offset=l_cs)
    bt = b.getf(gi, T["game"], "battle")
    b.emit("JNull", reg=bt, offset=l_cs)
    gr = b.getf(bt, T["battle"], "grid")
    b.emit("JNull", reg=gr, offset=l_cs)
    b.getf(gr, T["grid"], "cellSize", dst=cs)
    b.mark(l_cs)
    thr = b.const_f(float(link_cells) + 0.05)   # inclusive: exactly link_cells apart (6 cells = 3 units) are neighbours
    b.emit("Mul", dst=thr, a=thr, b=cs)
    say("cell size ", b.to_str(cs), ", link distance ", b.const_s("%g" % link_cells), " cells between centres\n")
    b.emit("Mul", dst=thr, a=thr, b=thr)

    def d2(s1, s2):
        x1, y1 = b.getf(s1, S, "x"), b.getf(s1, S, "y")
        x2, y2 = b.getf(s2, S, "x"), b.getf(s2, S, "y")
        dx, dy = b.reg(F64), b.reg(F64)
        b.emit("Sub", dst=dx, a=x1, b=x2); b.emit("Sub", dst=dy, a=y1, b=y2)
        b.emit("Mul", dst=dx, a=dx, b=dx); b.emit("Mul", dst=dy, a=dy, b=dy)
        b.emit("Add", dst=dx, a=dx, b=dy)
        return dx

    def dist_xy(s1, cx, cy):
        x1, y1 = b.getf(s1, S, "x"), b.getf(s1, S, "y")
        dx, dy = b.reg(F64), b.reg(F64)
        b.emit("Sub", dst=dx, a=x1, b=cx); b.emit("Sub", dst=dy, a=y1, b=cy)
        b.emit("Mul", dst=dx, a=dx, b=dx); b.emit("Mul", dst=dy, a=dy, b=dy)
        b.emit("Add", dst=dx, a=dx, b=dy)
        return b.call("native std.math_sqrt", [dx], "f64")

    # ---- collect own places (empty, or a unit with an owner) and own units
    L = Loop(b, zero, n)
    d = b.call("hl.types.ArrayObj.getDyn", [slots, L.i], "dyn")
    s = b.reg(S)
    b.emit("ToVirtual", dst=s, src=d)
    b.emit("JNull", reg=s, offset=L.cont)
    u = b.getf(s, S, "unit")
    l_empty, l_add = Label(), Label()
    b.emit("JNull", reg=u, offset=l_empty)
    ow = b.getf(u, U, "owner")
    b.emit("JNull", reg=ow, offset=L.cont)
    b.emit("SetArray", array=aU, index=m, src=u)
    p = b.getf(s, S, "player")
    b.emit("SetArray", array=aP, index=m, src=p)
    b.emit("Incr", dst=m)
    b.emit("JAlways", offset=l_add)
    b.mark(l_empty)
    b.mark(l_add)
    b.emit("SetArray", array=aS, index=np_, src=s)
    b.emit("Incr", dst=np_)
    L.close()
    emp_ = b.reg(I32); b.emit("Sub", dst=emp_, a=np_, b=m)
    say("own places ", b.to_str(np_), " (units ", b.to_str(m), ", empty ", b.to_str(emp_), ")\n")
    b.emit("JSLt", a=m, b=one, offset=out)
    b.emit("JSLt", a=np_, b=b.const_i(2), offset=out)

    # ---- link distance: max(ISLAND_CELLS cells, NN_FACTOR x median nearest-neighbour distance), squared
    # (the game spreads own places >= settings.minFriendDist apart, far more than 4 cells: with a fixed 4-cell
    #  link every place was alone and the mod kept the game's placement - seen in game 2026-12-21)
    nnd = alloc(F64)
    Li = Loop(b, zero, np_)
    si0 = b.reg(S); b.emit("GetArray", dst=si0, array=aS, index=Li.i)
    bn = b.reg(F64); b.emit("Mov", dst=bn, src=b.const_f(1e30))
    Lj = Loop(b, zero, np_)
    b.emit("JEq", a=Lj.i, b=Li.i, offset=Lj.cont)
    sj0 = b.reg(S); b.emit("GetArray", dst=sj0, array=aS, index=Lj.i)
    dd0 = d2(si0, sj0)
    b.emit("JNotLt", a=dd0, b=bn, offset=Lj.cont)
    b.emit("Mov", dst=bn, src=dd0)
    Lj.close()
    b.emit("SetArray", array=nnd, index=Li.i, src=bn)
    Li.close()
    # insertion sort of nnd (squared distances; the median of squares = square of the median)
    Li = Loop(b, one, np_)
    key_ = b.reg(F64); b.emit("GetArray", dst=key_, array=nnd, index=Li.i)
    jx = b.reg(I32); b.emit("Sub", dst=jx, a=Li.i, b=one)
    l_ins, l_ins_end = Label(), Label()
    b.mark(l_ins, loop=True)
    b.emit("JSLt", a=jx, b=zero, offset=l_ins_end)
    vj = b.reg(F64); b.emit("GetArray", dst=vj, array=nnd, index=jx)
    b.emit("JNotLt", a=key_, b=vj, offset=l_ins_end)
    jx1 = b.reg(I32); b.emit("Add", dst=jx1, a=jx, b=one)
    b.emit("SetArray", array=nnd, index=jx1, src=vj)
    b.emit("Sub", dst=jx, a=jx, b=one)
    b.emit("JAlways", offset=l_ins)
    b.mark(l_ins_end)
    jx2 = b.reg(I32); b.emit("Add", dst=jx2, a=jx, b=one)
    b.emit("SetArray", array=nnd, index=jx2, src=key_)
    Li.close()
    say("distance to the nearest own place, cells (sorted):")
    L = Loop(b, zero, np_)
    dv = b.reg(F64); b.emit("GetArray", dst=dv, array=nnd, index=L.i)
    dq = b.call("native std.math_sqrt", [dv], "f64")
    b.emit("SDiv", dst=dq, a=dq, b=cs)
    b.emit("Mul", dst=dq, a=dq, b=b.const_f(10.0))
    dr = b.call("hxd.$Math.round", [dq], "i32")
    say(" ", b.to_str(dr))
    L.close()
    say(" (x0.1)\n")

    # ---- islands: lab[i] = i, relax lab[i] = min(lab[j]) over neighbours until nothing changes
    L = Loop(b, zero, np_)
    b.emit("SetArray", array=lab, index=L.i, src=L.i)
    b.emit("SetArray", array=used, index=L.i, src=zero)
    b.emit("SetArray", array=cnt, index=L.i, src=zero)
    L.close()
    changed = b.reg("bool")
    l_rep = Label()
    b.mark(l_rep, loop=True)
    b.emit("Bool", dst=changed, value=False)
    Li = Loop(b, zero, np_)
    si = b.reg(S); b.emit("GetArray", dst=si, array=aS, index=Li.i)
    Lj = Loop(b, zero, np_)
    sj = b.reg(S); b.emit("GetArray", dst=sj, array=aS, index=Lj.i)
    dd = d2(si, sj)
    b.emit("JNotLt", a=dd, b=thr, offset=Lj.cont)       # not neighbours (d^2 >= thr^2)
    li, lj = b.reg(I32), b.reg(I32)
    b.emit("GetArray", dst=li, array=lab, index=Li.i); b.emit("GetArray", dst=lj, array=lab, index=Lj.i)
    b.emit("JSGte", a=lj, b=li, offset=Lj.cont)
    b.emit("SetArray", array=lab, index=Li.i, src=lj)
    b.emit("Bool", dst=changed, value=True)
    Lj.close()
    Li.close()
    b.emit("JTrue", cond=changed, offset=l_rep)
    # sizes, and "is there an island" (some place shares its label)
    L = Loop(b, zero, np_)
    lb = b.reg(I32); b.emit("GetArray", dst=lb, array=lab, index=L.i)
    c = b.reg(I32); b.emit("GetArray", dst=c, array=cnt, index=lb)
    b.emit("Incr", dst=c)
    b.emit("SetArray", array=cnt, index=lb, src=c)
    L.close()
    maxc = b.const_i(0)
    L = Loop(b, zero, np_)
    c2 = b.reg(I32); b.emit("GetArray", dst=c2, array=cnt, index=L.i)
    b.emit("JSLte", a=c2, b=maxc, offset=L.cont)
    b.emit("Mov", dst=maxc, src=c2)
    L.close()
    say("islands (places):")
    L = Loop(b, zero, np_)
    c9 = b.reg(I32); b.emit("GetArray", dst=c9, array=cnt, index=L.i)
    b.emit("JSLte", a=c9, b=zero, offset=L.cont)
    say(" ", b.to_str(c9))
    L.close()
    say("\n")
    b.emit("JSLt", a=maxc, b=b.const_i(2), offset=out)  # no island: keep the game's placement

    # ---- shortest paths between own places along links (Floyd-Warshall), D[i*np + j]; INF = not connected
    nn2 = b.reg(I32); b.emit("Mul", dst=nn2, a=np_, b=np_)
    tyD = b.reg(T["tytype"]); b.emit("Type", dst=tyD, ty=F64)
    D = b.reg(T["arr"]); b.call("native std.alloc_array", [tyD, nn2], dst=D)
    INF = b.const_f(1e30)

    def didx(i_, j_):
        r_ = b.reg(I32)
        b.emit("Mul", dst=r_, a=i_, b=np_)
        b.emit("Add", dst=r_, a=r_, b=j_)
        return r_

    Li = Loop(b, zero, np_)
    sa = b.reg(S); b.emit("GetArray", dst=sa, array=aS, index=Li.i)
    Lj = Loop(b, zero, np_)
    sb_ = b.reg(S); b.emit("GetArray", dst=sb_, array=aS, index=Lj.i)
    dv2 = d2(sa, sb_)
    val = b.reg(F64); b.emit("Mov", dst=val, src=INF)
    l_far = Label()
    b.emit("JNotLt", a=dv2, b=thr, offset=l_far)
    b.call("native std.math_sqrt", [dv2], "f64", dst=val)
    b.mark(l_far)
    b.emit("SetArray", array=D, index=didx(Li.i, Lj.i), src=val)
    Lj.close()
    Li.close()
    Lk_ = Loop(b, zero, np_)
    Li = Loop(b, zero, np_)
    dik = b.reg(F64); b.emit("GetArray", dst=dik, array=D, index=didx(Li.i, Lk_.i))
    b.emit("JNotLt", a=dik, b=INF, offset=Li.cont)
    Lj = Loop(b, zero, np_)
    dkj = b.reg(F64); b.emit("GetArray", dst=dkj, array=D, index=didx(Lk_.i, Lj.i))
    b.emit("Add", dst=dkj, a=dkj, b=dik)
    ij = didx(Li.i, Lj.i)
    dij = b.reg(F64); b.emit("GetArray", dst=dij, array=D, index=ij)
    b.emit("JNotLt", a=dkj, b=dij, offset=Lj.cont)
    b.emit("SetArray", array=D, index=ij, src=dkj)
    Lj.close()
    Li.close()
    Lk_.close()

    def key(unit_reg):
        """position in the companions panel: owner.uiPrefs.orderedUnits (the order the player sees and drags);
        units missing there come after, in owner.allUnits order (1000 + index)"""
        o = b.getf(unit_reg, U, "owner")
        res = b.reg(I32)
        nul = b.reg(x.arg_type("hl.types.ArrayObj.indexOf", 2))
        b.emit("Null", dst=nul)
        l_fb, l_done = Label(), Label()
        up = b.getf(o, T["bp"], "uiPrefs")
        b.emit("JNull", reg=up, offset=l_fb)
        ou = b.getf(up, T["uiprefs"], "orderedUnits")
        b.emit("JNull", reg=ou, offset=l_fb)
        b.call("hl.types.ArrayObj.indexOf", [ou, unit_reg, nul], "i32", dst=res)
        b.emit("JSGte", a=res, b=zero, offset=l_done)
        b.mark(l_fb)
        au = b.getf(o, T["bp"], "allUnits")
        b.call("hl.types.ArrayObj.indexOf", [au, unit_reg, nul], "i32", dst=res)
        b.emit("Add", dst=res, a=res, b=b.const_i(1000))
        b.mark(l_done)
        return res

    # ---- selection sort of units (+ their players) by list index
    Li = Loop(b, zero, m)
    best = b.reg(I32); b.emit("Mov", dst=best, src=Li.i)
    ub = b.reg(U); b.emit("GetArray", dst=ub, array=aU, index=Li.i)
    bk = key(ub)
    j0 = b.reg(I32); b.emit("Add", dst=j0, a=Li.i, b=one)
    Lj = Loop(b, j0, m)
    uj = b.reg(U); b.emit("GetArray", dst=uj, array=aU, index=Lj.i)
    kj = key(uj)
    b.emit("JSGte", a=kj, b=bk, offset=Lj.cont)
    b.emit("Mov", dst=best, src=Lj.i)
    b.emit("Mov", dst=bk, src=kj)
    Lj.close()
    t1, t2 = b.reg(U), b.reg(U)
    b.emit("GetArray", dst=t1, array=aU, index=Li.i); b.emit("GetArray", dst=t2, array=aU, index=best)
    b.emit("SetArray", array=aU, index=Li.i, src=t2); b.emit("SetArray", array=aU, index=best, src=t1)
    q1, q2 = b.reg(P), b.reg(P)
    b.emit("GetArray", dst=q1, array=aP, index=Li.i); b.emit("GetArray", dst=q2, array=aP, index=best)
    b.emit("SetArray", array=aP, index=Li.i, src=q2); b.emit("SetArray", array=aP, index=best, src=q1)
    Li.close()

    say("units in list order:")
    L = Loop(b, zero, m)
    un = b.reg(U); b.emit("GetArray", dst=un, array=aU, index=L.i)
    nm = b.getf(un, U, "name")
    say(" ", b.to_str(key(un)), ":", b.to_str(nm))
    L.close()
    say("\n")

    # ---- order the places: islands from the biggest, spiral inside each
    ko = b.const_i(0)
    w = b.const_f(CENTER_WEIGHT)
    big = b.const_f(1e30)
    l_isl, l_isl_end = Label(), Label()
    b.mark(l_isl, loop=True)
    b.emit("JSGte", a=ko, b=np_, offset=l_isl_end)
    # biggest island not done yet (cnt of a label > 0; first in the game's order on ties)
    bl = b.reg(I32); b.emit("Sub", dst=bl, a=zero, b=one)
    bc = b.const_i(0)
    L = Loop(b, zero, np_)
    c3 = b.reg(I32); b.emit("GetArray", dst=c3, array=cnt, index=L.i)
    b.emit("JSLte", a=c3, b=bc, offset=L.cont)
    b.emit("Mov", dst=bc, src=c3)
    b.emit("Mov", dst=bl, src=L.i)
    L.close()
    b.emit("JSLt", a=bl, b=zero, offset=l_isl_end)
    b.emit("SetArray", array=cnt, index=bl, src=zero)  # mark the island done
    # island centroid
    cx, cy = b.const_f(0.0), b.const_f(0.0)
    L = Loop(b, zero, np_)
    l4 = b.reg(I32); b.emit("GetArray", dst=l4, array=lab, index=L.i)
    b.emit("JNotEq", a=l4, b=bl, offset=L.cont)
    s4 = b.reg(S); b.emit("GetArray", dst=s4, array=aS, index=L.i)
    vx, vy = b.getf(s4, S, "x"), b.getf(s4, S, "y")
    b.emit("Add", dst=cx, a=cx, b=vx); b.emit("Add", dst=cy, a=cy, b=vy)
    L.close()
    bcf = b.reg(F64); b.emit("ToSFloat", dst=bcf, src=bc)
    b.emit("SDiv", dst=cx, a=cx, b=bcf); b.emit("SDiv", dst=cy, a=cy, b=bcf)
    # graph centre of the island: the member whose longest shortest path to another member is the smallest
    ci = b.reg(I32); b.emit("Sub", dst=ci, a=zero, b=one)
    cbest = b.reg(F64); b.emit("Mov", dst=cbest, src=big)
    Li = Loop(b, zero, np_)
    la_ = b.reg(I32); b.emit("GetArray", dst=la_, array=lab, index=Li.i)
    b.emit("JNotEq", a=la_, b=bl, offset=Li.cont)
    ecc = b.const_f(0.0)
    Lj = Loop(b, zero, np_)
    lb_ = b.reg(I32); b.emit("GetArray", dst=lb_, array=lab, index=Lj.i)
    b.emit("JNotEq", a=lb_, b=bl, offset=Lj.cont)
    dd_ = b.reg(F64); b.emit("GetArray", dst=dd_, array=D, index=didx(Li.i, Lj.i))
    b.emit("JNotLt", a=ecc, b=dd_, offset=Lj.cont)
    b.emit("Mov", dst=ecc, src=dd_)
    Lj.close()
    b.emit("JNotLt", a=ecc, b=cbest, offset=Li.cont)
    b.emit("Mov", dst=cbest, src=ecc)
    b.emit("Mov", dst=ci, src=Li.i)
    Li.close()
    b.emit("JSLt", a=ci, b=zero, offset=out)
    sc_ = b.reg(S); b.emit("GetArray", dst=sc_, array=aS, index=ci)
    px, py = b.reg(F64), b.reg(F64)
    b.getf(sc_, S, "x", dst=px); b.getf(sc_, S, "y", dst=py)
    wcur = b.reg(F64); b.emit("Mov", dst=wcur, src=w)
    # elongated island (variance along the main axis > ELONGATED x across): fill from one end to the other
    # (start at the place farthest from the centroid, then always the nearest free place), else spiral
    sxx, syy, sxy = b.const_f(0.0), b.const_f(0.0), b.const_f(0.0)
    far = b.reg(F64); b.emit("Mov", dst=far, src=b.const_f(-1.0))
    fx, fy = b.reg(F64), b.reg(F64)
    b.emit("Mov", dst=fx, src=cx); b.emit("Mov", dst=fy, src=cy)
    L = Loop(b, zero, np_)
    l7 = b.reg(I32); b.emit("GetArray", dst=l7, array=lab, index=L.i)
    b.emit("JNotEq", a=l7, b=bl, offset=L.cont)
    s7 = b.reg(S); b.emit("GetArray", dst=s7, array=aS, index=L.i)
    x7, y7 = b.getf(s7, S, "x"), b.getf(s7, S, "y")
    ex, ey = b.reg(F64), b.reg(F64)
    b.emit("Sub", dst=ex, a=x7, b=cx); b.emit("Sub", dst=ey, a=y7, b=cy)
    t7 = b.reg(F64)
    b.emit("Mul", dst=t7, a=ex, b=ex); b.emit("Add", dst=sxx, a=sxx, b=t7)
    r7 = b.reg(F64); b.emit("Mov", dst=r7, src=t7)
    b.emit("Mul", dst=t7, a=ey, b=ey); b.emit("Add", dst=syy, a=syy, b=t7)
    b.emit("Add", dst=r7, a=r7, b=t7)
    b.emit("Mul", dst=t7, a=ex, b=ey); b.emit("Add", dst=sxy, a=sxy, b=t7)
    b.emit("JNotLt", a=far, b=r7, offset=L.cont)
    b.emit("Mov", dst=far, src=r7); b.emit("Mov", dst=fx, src=x7); b.emit("Mov", dst=fy, src=y7)
    L.close()
    tr, det, hf = b.reg(F64), b.reg(F64), b.const_f(0.5)
    b.emit("Add", dst=tr, a=sxx, b=syy)
    b.emit("Mul", dst=det, a=sxx, b=syy)
    t8 = b.reg(F64); b.emit("Mul", dst=t8, a=sxy, b=sxy); b.emit("Sub", dst=det, a=det, b=t8)
    b.emit("Mul", dst=tr, a=tr, b=hf)                       # tr = trace / 2
    disc = b.reg(F64); b.emit("Mul", dst=disc, a=tr, b=tr); b.emit("Sub", dst=disc, a=disc, b=det)
    l_pos = Label()
    zf = b.const_f(0.0)
    b.emit("JNotLt", a=disc, b=zf, offset=l_pos)
    b.emit("Mov", dst=disc, src=zf)
    b.mark(l_pos)
    sq = b.call("native std.math_sqrt", [disc], "f64")
    l1v, l2v = b.reg(F64), b.reg(F64)
    b.emit("Add", dst=l1v, a=tr, b=sq); b.emit("Sub", dst=l2v, a=tr, b=sq)
    b.emit("Mul", dst=l2v, a=l2v, b=b.const_f(ELONGATED))
    l_round = Label()
    b.emit("JNotLt", a=l2v, b=l1v, offset=l_round)          # l1 <= ELONGATED * l2 -> round
    b.emit("Mov", dst=px, src=fx); b.emit("Mov", dst=py, src=fy)
    b.emit("Mov", dst=wcur, src=zf)
    b.mark(l_round)
    # take its bc places (spiral, or end to end)
    Lk = Loop(b, zero, bc)
    bi = b.reg(I32); b.emit("Sub", dst=bi, a=zero, b=one)
    bd = b.reg(F64); b.emit("Mov", dst=bd, src=big)
    L = Loop(b, zero, np_)
    l5 = b.reg(I32); b.emit("GetArray", dst=l5, array=lab, index=L.i)
    b.emit("JNotEq", a=l5, b=bl, offset=L.cont)
    u5 = b.reg(I32); b.emit("GetArray", dst=u5, array=used, index=L.i)
    b.emit("JNotEq", a=u5, b=zero, offset=L.cont)
    s5 = b.reg(S); b.emit("GetArray", dst=s5, array=aS, index=L.i)
    e1 = dist_xy(s5, px, py)
    e2 = b.reg(F64); b.emit("GetArray", dst=e2, array=D, index=didx(ci, L.i))   # path length to the centre
    b.emit("Mul", dst=e2, a=e2, b=wcur)
    b.emit("Add", dst=e1, a=e1, b=e2)
    b.emit("JNotLt", a=e1, b=bd, offset=L.cont)
    b.emit("Mov", dst=bd, src=e1)
    b.emit("Mov", dst=bi, src=L.i)
    L.close()
    b.emit("JSLt", a=bi, b=zero, offset=out)
    b.emit("SetArray", array=used, index=bi, src=one)
    s6 = b.reg(S); b.emit("GetArray", dst=s6, array=aS, index=bi)
    b.emit("SetArray", array=aO, index=ko, src=s6)
    b.emit("Incr", dst=ko)
    b.getf(s6, S, "x", dst=px); b.getf(s6, S, "y", dst=py)
    Lk.close()
    b.emit("JAlways", offset=l_isl)
    b.mark(l_isl_end)
    b.emit("JNotEq", a=ko, b=np_, offset=out)            # safety: every place ordered once

    # ---- deal: unit k (+ its player) -> place k, the rest empty
    nulu = b.reg(U); b.emit("Null", dst=nulu)
    nulp = b.reg(P); b.emit("Null", dst=nulp)
    L = Loop(b, zero, np_)
    so = b.reg(S); b.emit("GetArray", dst=so, array=aO, index=L.i)
    l_emp, l_next = Label(), Label()
    b.emit("JSGte", a=L.i, b=m, offset=l_emp)
    ua = b.reg(U); b.emit("GetArray", dst=ua, array=aU, index=L.i)
    pa = b.reg(P); b.emit("GetArray", dst=pa, array=aP, index=L.i)
    b.setf(so, S, "unit", ua)
    b.setf(so, S, "player", pa)
    b.emit("JAlways", offset=l_next)
    b.mark(l_emp)
    b.setf(so, S, "unit", nulu)
    b.setf(so, S, "player", nulp)
    b.mark(l_next)
    L.close()
    b.emit("Bool", dst=done, value=True)
    b.mark(out)
    l_kept, l_w = Label(), Label()
    b.emit("JFalse", cond=done, offset=l_kept)
    say("result: units re-dealt by the companions list\n")
    b.emit("JAlways", offset=l_w)
    b.mark(l_kept)
    say("result: game placement kept (no island / nothing to do)\n")
    b.mark(l_w)
    b.call("sys.io.$File.saveContent", [b.const_s(MOD_FOLDER + "/last_formation.txt"), msg])
    b.emit("EndTrap", exc=exc)
    b.mark(handler)
    v = b.reg("void")
    b.emit("Ret", ret=v)
    return b.finish()


def apply(x, link_cells=LINK_CELLS, log=print):
    import mod_levels
    T = _types(x)
    f_new = build_arrange(x, T, link_cells)
    fi = x.fn("battle.Gen.spawnUnitAndSlots")
    fn = x.function(fi)
    mod_levels.prepend(x, fi, _mk("Call1", {"dst": mod_levels._void_reg(x, fn), "fun": f_new, "arg0": 0}))
    log("formation: own units fill the biggest islands of battle places first (neighbour centres <= %g cells), "
        "companions list order, spiral inside a round island, end to end in an elongated one "
        "(lf_arrange f@%d -> battle.Gen.spawnUnitAndSlots f@%d)"
        % (link_cells, f_new, fi))
