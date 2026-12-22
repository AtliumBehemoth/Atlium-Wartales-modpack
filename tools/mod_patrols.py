"""Mod 8 (mods.ini patrols, wanted_patrols): how many guard patrols roam (and hunt the troop) while it is wanted.

The game (checked 2026-12-21, st.player.SystemicDirector.checkSpawnOnRoads, systemic info `patrol` =
ent.roaming.Patrol, created with max = constant PatrolLimit 5, spawn time 180):
    limit = PatrolLimit * (player inside a city ? 2 : 1) + ceil(wanted level)      (wanted level 0..5)
    -> not wanted: 5 (10 in a city); wanted level L: 5 + L (10 + L in a city), at most 10 (15)
A new patrol spawns on a road only while the number of patrols is below the limit.

This mod replaces the `limit + ceil(level)` Add by wp_limit(limit, ceil(level)):
    level > 0 -> wanted_patrols (mods.ini, 0..100, default 25; user 2026-12-21, was 15 in 1.14)
    level = 0 -> the game value (unchanged)
The spawn speed is not changed.

Second cap (found 2026-12-21 when the user still saw few guards): patrols only spawn on road splines whose
props.roamings list `patrol` with a `max` (world data; RegionWorldwide.prefab has patrol max 1), and only on
roads within 130 (300 in biome 3) of the player; every existing patrol takes one place of its road (closure
f@58443 removes the slot). With 1 place per road only a few patrols can exist near the troop whatever the limit.
wp_road_max(this, info, road max) replaces the `Mov limit = road.max` of the slot loop: for the `patrol` info,
a road that allows patrols (max > 0) and a wanted troop (level > 0) -> max(road max, wanted_patrols_per_road)
(mods.ini, default 3; 1.16 used wanted_patrols = 25 here, far too many - user 2026-12-21);
otherwise the game value. Roads without patrols keep none; nothing changes while not wanted.

Spawn speed (user 2026-12-21): every frame `info.spawn += dt / (info.time / (inside a city ? 6 : 1))`, a road
spawn is tried at spawn >= 0.5 (patrol time = 180). wp_time(this, info) replaces the `info.time` read:
patrol info + wanted troop -> time / wanted_patrols_spawn_speed (default 3), otherwise the game time.
Spawn point (the real bottleneck, user 2026-12-21): a road point qualifies only if it is 100..300 from the troop,
NOT inside the camera frustum, on the navmesh, and >= 150 (50 in a city) from every existing patrol; otherwise the
next point / road is tried and after all of them spawn -= 0.1. With a zoomed-out camera near a town most points are
on screen, so x3 spawn speed changed little. While wanted, for the patrol systemic: spacing 150 -> 50
(wp_spacing), nearest point 100 -> 80 (wp_mind2), the frustum test is skipped (wp_seen) - patrols may appear on
screen, but never closer than 80. A spawned patrol does not look for the troop: it walks its road and aggroes
only within getAggroRange (GuardWantedAggroRadiusMin 20 .. Max 50 by wanted level).
Caravans, convoys and the other systemic groups are untouched (all patches check info == this.patrol).
"""
from hlasm import FB, Label, PatchError, _mk

WANTED_PATROLS = 25
SPACING = 50     # min distance between patrols at spawn while wanted (game 150; 50 in a city); mods.ini wanted_patrols_spacing
MIN_DIST = 80    # nearest spawn point to the troop while wanted (game 100); mods.ini wanted_patrols_min_distance
SPAWN_VISIBLE = True  # mods.ini wanted_patrols_spawn_visible: skip the camera frustum test while wanted
ANY_ROAD = True   # mods.ini wanted_patrols_any_road: while wanted patrols may use any near road (game: only roads listing them)
SPAWN_SPEED = 3  # mods.ini wanted_patrols_spawn_speed: patrols appear N times as often while wanted
PER_ROAD = 3  # mods.ini wanted_patrols_per_road (user 2026-12-21; the game has 1 place per road)


def build_limit(x, n):
    b = FB(x, "wp_limit", [x.t("f64"), x.t("f64")], x.t("f64"))
    l_game = Label()
    zero = b.const_f(0.0)
    b.emit("JSLte", a=1, b=zero, offset=l_game)
    b.emit("Ret", ret=b.const_f(float(n)))
    b.mark(l_game)
    r = b.reg("f64")
    b.emit("Add", dst=r, a=0, b=1)
    b.emit("Ret", ret=r)
    return b.finish()


def build_road_max(x, n):
    T_SD, T_GAME = x.t("st.player.SystemicDirector"), x.t("Game")
    t_info = x.field_type(T_SD, "patrol")
    b = FB(x, "wp_road_max", [T_SD, t_info, x.t("i32")], x.t("i32"))
    exc = b.reg("dyn")
    handler, game_v = Label(), Label()
    b.emit("Trap", exc=exc, offset=handler)
    b.emit("JSLte", a=2, b=b.const_i(0), offset=game_v)       # road without patrols: keep 0
    pat = b.getf(0, T_SD, "patrol")
    b.emit("JNotEq", a=1, b=pat, offset=game_v)               # only the patrol systemic
    g = b.getf(0, T_SD, "game")
    b.emit("JNull", reg=g, offset=game_v)
    st = b.getf(g, T_GAME, "state")
    b.emit("JNull", reg=st, offset=game_v)
    w = b.call("st.GameState.get_wanted", [st], x.ret_type("st.GameState.get_wanted"))
    b.emit("JNull", reg=w, offset=game_v)
    lvl = b.call("st.player.Wanted.getWantedLevel", [w], "i32")
    b.emit("JSLte", a=lvl, b=b.const_i(0), offset=game_v)     # not wanted
    k = b.const_i(n)
    b.emit("JSGte", a=2, b=k, offset=game_v)                  # road max already >= n
    b.emit("EndTrap", exc=exc)
    b.emit("Ret", ret=k)
    b.mark(game_v)
    b.emit("EndTrap", exc=exc)
    b.emit("Ret", ret=2)
    b.mark(handler)
    b.emit("Ret", ret=2)
    return b.finish()


def build_time(x, k):
    T_SD, T_GAME = x.t("st.player.SystemicDirector"), x.t("Game")
    t_info = x.field_type(T_SD, "patrol")
    b = FB(x, "wp_time", [T_SD, t_info], x.t("f64"))
    t = b.getf(1, t_info, "time")
    exc = b.reg("dyn")
    handler, out = Label(), Label()
    b.emit("Trap", exc=exc, offset=handler)
    pat = b.getf(0, T_SD, "patrol")
    b.emit("JNotEq", a=1, b=pat, offset=out)
    g = b.getf(0, T_SD, "game")
    b.emit("JNull", reg=g, offset=out)
    st = b.getf(g, T_GAME, "state")
    b.emit("JNull", reg=st, offset=out)
    w = b.call("st.GameState.get_wanted", [st], x.ret_type("st.GameState.get_wanted"))
    b.emit("JNull", reg=w, offset=out)
    lvl = b.call("st.player.Wanted.getWantedLevel", [w], "i32")
    b.emit("JSLte", a=lvl, b=b.const_i(0), offset=out)
    r = b.reg("f64")
    b.emit("SDiv", dst=r, a=t, b=b.const_f(float(k)))
    b.emit("EndTrap", exc=exc)
    b.emit("Ret", ret=r)
    b.mark(out)
    b.emit("EndTrap", exc=exc)
    b.emit("Ret", ret=t)
    b.mark(handler)
    b.emit("Ret", ret=t)
    return b.finish()


def _wanted_patrol(b, x, T_SD, T_GAME, info_reg, no):
    """emit: jump to `no` unless info_reg is the patrol systemic and the troop is wanted (level > 0)"""
    pat = b.getf(0, T_SD, "patrol")
    b.emit("JNotEq", a=info_reg, b=pat, offset=no)
    g = b.getf(0, T_SD, "game")
    b.emit("JNull", reg=g, offset=no)
    st = b.getf(g, T_GAME, "state")
    b.emit("JNull", reg=st, offset=no)
    w = b.call("st.GameState.get_wanted", [st], x.ret_type("st.GameState.get_wanted"))
    b.emit("JNull", reg=w, offset=no)
    lvl = b.call("st.player.Wanted.getWantedLevel", [w], "i32")
    b.emit("JSLte", a=lvl, b=b.const_i(0), offset=no)


def build_pick_int(x, name, wanted_v, game_v):
    """name(this, info) -> wanted_v for the patrol systemic while wanted, else game_v"""
    T_SD, T_GAME = x.t("st.player.SystemicDirector"), x.t("Game")
    t_info = x.field_type(T_SD, "patrol")
    b = FB(x, name, [T_SD, t_info], x.t("i32"))
    exc = b.reg("dyn")
    handler, no = Label(), Label()
    b.emit("Trap", exc=exc, offset=handler)
    _wanted_patrol(b, x, T_SD, T_GAME, 1, no)
    b.emit("EndTrap", exc=exc)
    b.emit("Ret", ret=b.const_i(wanted_v))
    b.mark(no)
    b.emit("EndTrap", exc=exc)
    b.emit("Ret", ret=b.const_i(game_v))
    b.mark(handler)
    b.emit("Ret", ret=b.const_i(game_v))
    return b.finish()


def build_seen(x, t_frustum, t_pos):
    """wp_seen(this, info, frustum, pos) -> false for the patrol systemic while wanted, else Frustum.hasPoint"""
    T_SD, T_GAME = x.t("st.player.SystemicDirector"), x.t("Game")
    t_info = x.field_type(T_SD, "patrol")
    b = FB(x, "wp_seen", [T_SD, t_info, t_frustum, t_pos], x.t("bool"))
    exc = b.reg("dyn")
    handler, no = Label(), Label()
    b.emit("Trap", exc=exc, offset=handler)
    _wanted_patrol(b, x, T_SD, T_GAME, 1, no)
    b.emit("EndTrap", exc=exc)
    f = b.reg("bool"); b.emit("Bool", dst=f, value=False)
    b.emit("Ret", ret=f)
    b.mark(no)
    b.emit("EndTrap", exc=exc)
    b.mark(handler)
    r = b.call("h3d.col.Frustum.hasPoint", [2, 3], "bool")
    b.emit("Ret", ret=r)
    return b.finish()


def patch_spawn_point(x, fn, log, spacing=SPACING, min_dist=MIN_DIST, visible=SPAWN_VISIBLE):
    """the spawn point checks of checkSpawnOnRoads, for the patrol systemic while wanted (user 2026-12-21)"""
    ops = fn.ops
    iv = lambda o: x.code.ints[o.df["ptr"].value].value
    done = []
    # (a) spacing to the other patrols: JFalse inCity; Int r=50; JAlways; Int r=150; Mul r*r
    for i in range(len(ops) - 1):
        o, m = ops[i], ops[i + 1]
        if o.op == "Int" and iv(o) == 150 and m.op == "Mul" and m.df["a"].value == o.df["dst"].value == m.df["b"].value \
                and ops[i - 2].op == "Int" and iv(ops[i - 2]) == 50:
            f = build_pick_int(x, "wp_spacing", spacing, 150)
            ops[i] = _mk("Call2", {"dst": o.df["dst"].value, "fun": f, "arg0": 0, "arg1": 2})
            done.append("spacing 150 -> %d (wp_spacing f@%d)" % (spacing, f))
            break
    # (b) nearest spawn distance^2: Int 90000; ToSFloat; JNotLt; Int 10000; ToSFloat; JNotLt
    for i in range(3, len(ops)):
        o = ops[i]
        if o.op == "Int" and iv(o) == 10000 and ops[i - 3].op == "Int" and iv(ops[i - 3]) == 90000:
            f = build_pick_int(x, "wp_mind2", min_dist * min_dist, 10000)
            ops[i] = _mk("Call2", {"dst": o.df["dst"].value, "fun": f, "arg0": 0, "arg1": 2})
            done.append("min distance 100 -> %d (wp_mind2 f@%d)" % (min_dist, f))
            break
    # (c) camera frustum: Call2 Frustum.hasPoint(frustum, pos) -> wp_seen(this, info, frustum, pos)
    hp = x.fn("h3d.col.Frustum.hasPoint")
    for i, o in enumerate(ops):
        if not visible:
            done.append("camera test as in the game")
            break
        if o.op == "Call2" and o.df["fun"].value == hp:
            a0, a1 = o.df["arg0"].value, o.df["arg1"].value
            f = build_seen(x, fn.regs[a0].value, fn.regs[a1].value)
            ops[i] = _mk("Call4", {"dst": o.df["dst"].value, "fun": f, "arg0": 0, "arg1": 2, "arg2": a0, "arg3": a1})
            done.append("may appear on screen (wp_seen f@%d)" % f)
            break
    if len(done) != 3:
        raise PatchError("checkSpawnOnRoads spawn point checks: %d of 3 found" % len(done))
    log("patrols: spawn point while wanted: " + "; ".join(done))


def patch_time(x, fn, k, log):
    t_info = x.field_type(x.t("st.player.SystemicDirector"), "patrol")
    f_time = x.field(t_info, "time")
    for i in range(min(40, len(fn.ops))):
        o = fn.ops[i]
        if o.op == "Field" and o.df["obj"].value == 2 and o.df["field"].value == f_time \
                and fn.regs[2].value == t_info:
            f_new = build_time(x, k)
            fn.ops[i] = _mk("Call2", {"dst": o.df["dst"].value, "fun": f_new, "arg0": 0, "arg1": 2})
            log("patrols: patrols appear x%g as often while wanted (wp_time f@%d)" % (k, f_new))
            return
    raise PatchError("checkSpawnOnRoads: info.time read not found")


def patch_any_road(x, fn, n, log):
    """for each road the slot count starts as `Int r = 0` (then road.roamings patrol max if the road lists patrols):
    while wanted the patrol systemic starts with n instead, so ANY near road gets places (user 2026-12-21: in a
    real save at wanted level 5 there was 1 patrol in the whole world - the roads near the troop allow none)"""
    ops = fn.ops
    for i in range(len(ops) - 1):
        o, j = ops[i], ops[i + 1]
        if o.op == "Int" and x.code.ints[o.df["ptr"].value].value == 0 and j.op == "JNull" and j.df["reg"].value == 3 \
                and i + 3 < len(ops) and ops[i + 3].op == "Mov" and ops[i + 3].df["dst"].value == o.df["dst"].value:
            f = build_pick_int(x, "wp_road_default", n, 0)
            ops[i] = _mk("Call2", {"dst": o.df["dst"].value, "fun": f, "arg0": 0, "arg1": 2})
            log("patrols: while wanted every near road gets %d patrol place(s), also roads without patrols "
                "(wp_road_default f@%d)" % (n, f))
            return
    raise PatchError("checkSpawnOnRoads: road slot count init not found")


def patch_road_max(x, fn, n, log):
    t_road = None
    for i in range(len(fn.ops) - 1):
        o, m = fn.ops[i], fn.ops[i + 1]
        if o.op == "Field" and m.op == "Mov" and m.df["src"].value == o.df["dst"].value:
            t = fn.regs[o.df["obj"].value].value
            d = x.code.types[t].definition
            if hasattr(d, "fields") and [x.S[f.name.value] for f in d.fields] == ["id", "max", "variants"] \
                    and x.S[d.fields[o.df["field"].value].name.value] == "max":
                f_new = build_road_max(x, n)
                fn.ops[i + 1] = _mk("Call3", {"dst": m.df["dst"].value, "fun": f_new, "arg0": 0, "arg1": 2,
                                              "arg2": m.df["src"].value})
                log("patrols: road patrol places while wanted -> max(road max, %d) (wp_road_max f@%d)" % (n, f_new))
                return
    raise PatchError("checkSpawnOnRoads: `limit = road roamings max` not found")


def apply(x, wanted_patrols=WANTED_PATROLS, per_road=PER_ROAD, spawn_speed=SPAWN_SPEED, spacing=SPACING,
          min_dist=MIN_DIST, visible=SPAWN_VISIBLE, any_road=ANY_ROAD, log=print):
    n = max(0, min(100, int(wanted_patrols)))
    n_road = max(0, min(100, int(per_road)))
    fi = x.fn("st.player.SystemicDirector.checkSpawnOnRoads")
    fn = x.function(fi)
    gwl = x.fn("st.player.Wanted.getWantedLevel")
    tf = x.t("f64")
    ops = fn.ops
    k = next((i for i, o in enumerate(ops) if o.op.startswith("Call") and "fun" in o.df and o.df["fun"].value == gwl), None)
    if k is None:
        raise PatchError("checkSpawnOnRoads: getWantedLevel call not found")
    # ToSFloat lvl; ceil; ToSFloat c; Add sum = limit + c   (within the next few ops)
    i_add = None
    for i in range(k + 1, min(k + 8, len(ops))):
        o = ops[i]
        if o.op == "Add" and fn.regs[o.df["dst"].value].value == tf:
            i_add = i
            break
    if i_add is None:
        raise PatchError("checkSpawnOnRoads: limit + ceil(wanted level) not found")
    o = ops[i_add]
    a, c = o.df["a"].value, o.df["b"].value
    # `b` is the ceil(level) operand (written right before), `a` the PatrolLimit-based limit
    prev_dst = {ops[j].df["dst"].value for j in range(k + 1, i_add) if "dst" in ops[j].df}
    if c not in prev_dst and a in prev_dst:
        a, c = c, a
    if c not in prev_dst or fn.regs[a].value != tf or fn.regs[c].value != tf:
        raise PatchError("checkSpawnOnRoads: unexpected operands of the patrol limit Add")
    f_new = build_limit(x, n)
    ops[i_add] = _mk("Call2", {"dst": o.df["dst"].value, "fun": f_new, "arg0": a, "arg1": c})
    log("patrols: checkSpawnOnRoads f@%d: while wanted the patrol limit = %d (wp_limit f@%d)" % (fi, n, f_new))
    patch_road_max(x, fn, n_road, log)
    if any_road:
        patch_any_road(x, fn, n_road, log)
    patch_spawn_point(x, fn, log, spacing=max(0, min(1000, int(spacing))),
                      min_dist=max(0, min(299, int(min_dist))), visible=bool(visible))
    k = max(1.0, min(100.0, float(spawn_speed)))
    if k != 1.0:
        patch_time(x, fn, k, log)
