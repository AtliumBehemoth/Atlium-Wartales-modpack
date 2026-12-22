"""Mod 7 (mods.ini lance_str): cavalry lances and mounted combat scale with Strength instead of Dexterity.

Data part: changes the game's data.cdb, shipped in res1.pak together with the level-18 template
(respak.py DATA_MODS; respak.patch_cdb calls patch()). Bytecode part: apply(x), called from patch.py.

What the game does (checked 2026-12-20 in data.cdb + bytecode):
  - skill damage = st.UnitStats.scaleDamage by props.dmgAttribute:
      0 Strength, 1 Dexterity, 2 BestOfTwo (max), 3 StrConst = Str * (1 + HorseConstDmgMultiplier 0.015 * Con),
      4 StrDexConst = (Str + Dex) * (1 + 0.015 * Con); base damage = round(skill factor * stat / 10)
  - a mounted rider and his horse share stats: UnitStats.get adds two parts (Guard: the bigger one) computed by
    st.UnitStats.getCombined from the constants HorseCombined<Stat> = [rider share, horse share]
    ("v = v0 * rider + v1 * mount"; for the horse unit the same, mirrored, so both units get the same value).
    A share of 1 takes the full stat (equipment, statuses); any other share takes the BASE stat
    (combinedStats.base / combinedStats.combinedBase) times the share, rounded.
  - every Lance item gives Dexterity (item type Lance, default bonus item LanceBase +6 Dex / +107 per level;
    LanceStart +4/+71 and LanceLegendaryRuinsG3 +6/+107 have their own).

What this mod changes (user's design 2026-12-20):
  1. items of type Lance: baseBonus attribute Dexterity -> Strength (same values)
  2. skills of mounted combat (Lance item skills, skills of classes with weapon type Lance or with mountData -
     Horseman + its branches Hussard/Dragoon/Cuirassier/DarkKnight/InsaneNoble, Gwenna, Whayne, war horses -
     and every skill their scripts reference as Skill.X): dmgAttribute / scaledValueAttribute Dexterity or
     BestOfTwo -> Strength, StrDexConst -> StrConst ("Dex with Str -> Str only"; Dex with another stat would be
     Str + that stat - the game has no such mode in these skills)
  3. HorseCombined<Stat> = COMBINED below (one table for rider and horse)
  4. bytecode: getCombined takes the FULL stat (with equipment) for every share, not the base stat for shares
     != 1 - otherwise the lance Strength bonus would be lost with the rider share 0.2
  5. separate knight classes (own stats, weapon type Lance - Gwenna, Whayne; NOT the Horseman specialisation
     and its branches, which have no stats of their own): Strength and Dexterity (value and upValue) are
     swapped when Dexterity grows faster
"""

import re

from hlasm import PatchError, _mk

STR, DEX, BEST, STRCONST, STRDEXCONST = 0, 1, 2, 3, 4
COMBINED = {  # HorseCombined<Stat>: [rider share, horse share]
    "Strength": [0.2, 1],  # user 2026-12-21 = game values (was [0.8, 0.4] in 1.8-1.11, [0.4, 0.8] in 1.12)
    "Dexterity": [1, 0.2],
    "Constitution": [0.2, 1],
    "Willpower": [1, 0.2],
    "CritHitPercent": [1, 0.2],
    "Movement": [0.2, 1],
}


def _stat(c, attr):
    for s in c.get("stats") or []:
        if s.get("attribute") == attr:
            return s
    return None


def mounted_skills(sh):
    """ids of all skills of mounted combat (see module doc, point 2)"""
    sk = {s["id"]: s for s in sh["skill"]["lines"]}
    roots = {(i.get("props") or {}).get("skill") for i in sh["item"]["lines"] if i.get("type") == "Lance"}
    for c in sh["unitClass"]["lines"]:
        p = c.get("props") or {}
        if p.get("mountData") or any(w.get("wp") == "Lance" for w in c.get("weaponTypes") or []):
            roots |= {b.get("skill") for b in c.get("baseSkills") or []}
            roots |= {s.get("skill") for s in (p.get("mountData") or {}).get("skills") or []}
    seen, todo = set(), [r for r in roots if r]
    while todo:
        s = todo.pop()
        if s in seen or s not in sk:
            continue
        seen.add(s)
        todo += [m for m in re.findall(r"Skill\.(\w+)", sk[s].get("script") or "") if m in sk]
    return seen


def patch(d, log=print):
    """d: parsed data.cdb (modified in place). Returns a summary dict."""
    sh = {s["name"]: s for s in d["sheets"]}
    items = [i for i in sh["item"]["lines"] if i.get("type") == "Lance"]
    if not items:
        raise SystemExit("lance_str: no items of type Lance in data.cdb")
    n_items = 0
    for i in items:
        for b in i.get("baseBonus") or []:
            if b.get("attribute") == "Dexterity":
                b["attribute"] = "Strength"
                n_items += 1

    ms = mounted_skills(sh)
    n_skills, n_strdex = [], []
    for s in sh["skill"]["lines"]:
        if s["id"] not in ms:
            continue
        p = s.get("props") or {}
        for k in ("dmgAttribute", "scaledValueAttribute"):
            if p.get(k) in (DEX, BEST):
                p[k] = STR
                n_skills.append(s["id"])
            elif p.get(k) == STRDEXCONST:
                p[k] = STRCONST
                n_strdex.append(s["id"])

    const = {l["id"]: l for l in sh["constant"]["lines"]}
    ch = []
    for stat, vals in COMBINED.items():
        c = const.get("HorseCombined" + stat)
        if not c or len(c.get("values") or []) != 2:
            raise SystemExit("lance_str: constant HorseCombined%s not found" % stat)
        old = [v.get("value") for v in c["values"]]
        if old != vals:
            for v, new in zip(c["values"], vals):
                v["value"] = new
            ch.append("%s %s->%s" % (stat, old, vals))

    n_classes = []
    for c in sh["unitClass"]["lines"]:
        if not any(w.get("wp") == "Lance" for w in c.get("weaponTypes") or []):
            continue
        s, x = _stat(c, "Strength"), _stat(c, "Dexterity")
        if s is None or x is None or (x.get("upValue") or 0) <= (s.get("upValue") or 0):
            continue
        for k in ("value", "upValue"):
            s[k], x[k] = x.get(k), s.get(k)
            for o in (s, x):
                if o[k] is None:
                    del o[k]
        n_classes.append(c["id"])

    log("lance_str: %d lance bonus(es) Dexterity -> Strength (%d Lance items); %d mounted skills, Dex/BestOfTwo -> "
        "Strength: %s; StrDexConst -> StrConst: %s; HorseCombined: %s; Str/Dex swapped in: %s"
        % (n_items, len(items), len(ms), ", ".join(n_skills), ", ".join(n_strdex) or "-", "; ".join(ch) or "-",
           ", ".join(n_classes) or "-"))
    return {"bonuses": n_items, "skills": n_skills, "strdex": n_strdex, "classes": n_classes, "combined": ch}


# ---------------------------------------------------------------- bytecode
def apply(x, log=print):
    """st.UnitStats.getCombined: own share != 1 reads `combinedStats.base`, partner share != 1 reads
    `combinedStats.combinedBase` (base stats, no equipment). Use the full stats instead: own -> `this` (the same
    object getCombined queries with get(this, name, &true) for a share of 1), partner -> `combinedStats.combined`."""
    fi = x.fn("st.UnitStats.getCombined")
    fn = x.function(fi)
    T_US = x.t("st.UnitStats")
    t_cs = x.field_type(T_US, "combinedStats")
    f_base, f_comb, f_cbase = x.field(t_cs, "base"), x.field(t_cs, "combined"), x.field(t_cs, "combinedBase")
    if x.field_type(t_cs, "base") != T_US or x.field_type(t_cs, "combinedBase") != T_US:
        raise PatchError("getCombined: unexpected combinedStats field types")
    f_cs = x.field(T_US, "combinedStats")
    cs_regs = {o.df["dst"].value for o in fn.ops if o.df.get("field") is not None and o.df["field"].value == f_cs
               and (o.op == "GetThis" or (o.op == "Field" and o.df["obj"].value == 0))}
    n_own = n_part = 0
    for i, o in enumerate(fn.ops):
        if o.op != "Field" or o.df["obj"].value not in cs_regs:
            continue
        if o.df["field"].value == f_base:
            fn.ops[i] = _mk("Mov", {"dst": o.df["dst"].value, "src": 0})
            n_own += 1
        elif o.df["field"].value == f_cbase:
            o.df["field"].value = f_comb
            n_part += 1
    if n_own != 1 or n_part != 1:
        raise PatchError("getCombined: base/combinedBase reads %d/%d, expected 1/1" % (n_own, n_part))
    log("lance_str: getCombined f@%d uses full stats (with equipment) for every share" % fi)
