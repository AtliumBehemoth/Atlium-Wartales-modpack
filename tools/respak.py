"""Level-18 skill template of the levels mod (mod 4): builds res1.pak with the level-18 skills of the enabled mods.

The levels mod owns the template: the "Level18" skill group, the level-18 tier in every skill tree, res1.pak and
the data.cdb hash. Other mods only register their skills in SKILLS_BY_MOD (mod 5 perk18 -> "Elite"). With
levels = 1 but no registered skill enabled there is nothing to add: no res1.pak (an empty group is impossible,
a separator starts at a skill line).

The game mounts res.pak, then res1.pak, res2.pak ... (hxd.fmt.pak.FileSystem.addRec replaces entries
with the same path), so res1.pak only has to hold the files we change:
  data.cdb            - the enabled skills appended at the END of the skill sheet under a new, last
                        separator "Level18" (skill group = separator index; appending keeps the indices of all
                        game groups - the code hard-codes some, e.g. 8 = Level12 = feats "Podvig", 5 = Strategy),
                        and {"skill": id, "minLevel": 18} in every unit class that has a skill tree
                        (max minLevel >= TREE_MIN: player classes, Captured, animals, ghosts, insects, ponies, war horses)
  lang/export_ru.xml  - Russian names/descriptions
  lang/export_en.xml  - English names/descriptions
Everything is read from the game's own res.pak, so it follows game updates.

Which tree tier a skill is in is decided by minLevel in the class baseSkills, NOT by the group; a skill point
of level L can only be spent on tiers <= L (st.unit.ClassProgressXP.getAllowedUpgrade), so a minLevel-18
skill can never be learnt before level 18.

Data-only mods (DATA_MODS: mods.ini key -> module with patch(d)) change data.cdb in the same res1.pak and work
without the levels mod: mod 7 lance_str (mod_lance.py). res1.pak is built when a level-18 skill or a data mod is on.

To add another level-18 skill: add an entry under its mod key in SKILLS_BY_MOD (mode 2 = Passive -> circle icon;
the game effect itself has to be implemented in bytecode, see mod_levels.apply_perk for Elite); a new mod key must
also exist in mods.ini / patch.MODS. "classes" (a CLASS_FILTERS key, default: every class with a tree) limits the
classes that get the skill, e.g. "ponies" for mod 6 horse18 "TirelessSteed" (mod_horse.py).

usage: respak.py build <game dir> <out res1.pak>
       respak.py sync <game dir>     - per mods.ini: install res1.pak (a level-18 skill or a data mod enabled) or remove ours
       respak.py remove <game dir>   - remove res1.pak if it is ours
Ownership: sha256 of the installed res1.pak is kept in _autobattle_mod/respak.json; a res1.pak that is not
ours is never overwritten or deleted.
"""
from i18n import tr, rel
import json
import struct
import sys
import zlib

GROUP_TITLE = "Level18"
MIN_LEVEL = 18
TREE_MIN = 10  # classes whose skill tree goes at least this far get the skills
SKILLS_BY_MOD = {  # mods.ini key -> level-18 skills it adds to the template
    "perk18": [{
        "id": "Elite",
        "icon_from": "EliteMercenaries",  # copy the icon of this game skill
        "mode": 2,  # Passive
        "ru": ("Элита", "Боец ходит 2 раза за ход: один раз за бой сразу после своего хода он получает еще один ход."),
        "en": ("Elite", "This unit acts twice per turn: once per battle it gets another turn right after its own."),
    }],
    "horse18": [{  # mod 6: effect in tools/mod_horse.py (st.player.Simulation.getTirednessScale)
        "id": "TirelessSteed",
        "icon_from": "Tireless",  # pony skill "Tireless" (run duration)
        "mode": 2,  # Passive
        "classes": "ponies",  # only ponies: Pony and its variants (props.parentCategory Pony); not the DLC war horses
        "ru": ("Неутомимый скакун",
               "Усталость отряда, уже сниженная остальными бонусами (еда, знамена, навыки), накапливается еще "
               "на {per_horse_less_tired}% медленнее. Складывается за каждого пони с этим навыком. Снижение усталости не больше 99%."),
        "en": ("Tireless Steed",
               "The troop's fatigue, already reduced by all other bonuses (food, banners, skills), builds up another "
               "{per_horse_less_tired}% slower. Stacks for every pony with this skill. Fatigue reduction is capped at 99%."),
    }],
}
CLASS_FILTERS = {  # skill "classes" -> which unit classes (data.cdb unitClass lines) get it in their tree
    None: lambda c: True,
    "ponies": lambda c: c["id"] == "Pony" or (c.get("props") or {}).get("parentCategory") == "Pony",
}
DATA_MODS = {"lance_str": "mod_lance"}  # mods.ini key -> module whose patch(d) changes the parsed data.cdb
PARAMS_DEFAULT = {"per_horse_less_tired": 10}  # mods.ini parameters usable as {name} in skill texts


def with_params(sk, on=None):
    """copy of a skill with {param} in its ru/en texts replaced by the mods.ini value (patch.read_mods)"""
    p = dict(PARAMS_DEFAULT)
    if on:
        p.update({k: on[k] for k in PARAMS_DEFAULT if k in on})
    p = {k: ("%g" % v if isinstance(v, (int, float)) else v) for k, v in p.items()}
    sk = dict(sk)
    for lang in ("ru", "en"):
        sk[lang] = tuple(t.format(**p) for t in sk[lang])
    return sk


ALL_SKILLS = [with_params(s) for v in SKILLS_BY_MOD.values() for s in v]


def enabled_skills(on):
    """level-18 skills to install for the mods.ini state `on` (patch.read_mods); empty without the levels mod"""
    if not on.get("levels"):
        return []
    return [with_params(s, on) for k, v in SKILLS_BY_MOD.items() if on.get(k) for s in v]


def enabled_data(on):
    """data-only mods to apply for the mods.ini state `on` (DATA_MODS keys, in order)"""
    return [k for k in DATA_MODS if on.get(k)]


# ---------------------------------------------------------------- pak
def read_pak_index(path):
    f = open(path, "rb")
    assert f.read(3) == b"PAK"
    f.read(1)
    hsize, _ = struct.unpack("<ii", f.read(8))
    files = {}

    def node(prefix):
        n = f.read(1)[0]
        name = f.read(n).decode("utf8")
        fl = f.read(1)[0]
        p = prefix + "/" + name if prefix else name
        if fl & 1:
            for _ in range(struct.unpack("<i", f.read(4))[0]):
                node(p)
        else:
            pos = struct.unpack("<d", f.read(8))[0] if fl & 2 else struct.unpack("<I", f.read(4))[0]
            size, _chk = struct.unpack("<ii", f.read(8))
            files[p] = (hsize + int(pos), size)
    node("")
    return f, files


def read_files(pak, names):
    f, files = read_pak_index(pak)
    out = {}
    for n in names:
        if n not in files:
            raise SystemExit("file %s not found in %s" % (n, pak))
        pos, size = files[n]
        f.seek(pos)
        out[n] = f.read(size)
    return out


def write_pak(path, files):
    """files: {"a/b.ext": bytes}; version 0 pak (uint32 positions)"""
    tree = {}
    for p, data in files.items():
        parts = p.split("/")
        d = tree
        for x in parts[:-1]:
            d = d.setdefault(x, {})
        d[parts[-1]] = data
    body = bytearray()
    hdr = bytearray()

    def emit(name, v):
        nb = name.encode("utf8")
        hdr.append(len(nb)); hdr.extend(nb)
        if isinstance(v, dict):
            hdr.append(1); hdr.extend(struct.pack("<i", len(v)))
            for k, x in v.items():
                emit(k, x)
        else:
            chk = zlib.adler32(v)
            if chk >= 1 << 31:
                chk -= 1 << 32
            hdr.append(0); hdr.extend(struct.pack("<Iii", len(body), len(v), chk))
            body.extend(v)
    emit("", tree)
    hsize = 12 + len(hdr) + 4
    with open(path, "wb") as f:
        f.write(b"PAK\x00" + struct.pack("<ii", hsize, len(body)) + hdr + b"DATA" + body)


# ---------------------------------------------------------------- data
def patch_cdb(raw, skills, data=(), log=None):
    d = json.loads(raw.decode("utf8"))
    sh = {s["name"]: s for s in d["sheets"]}
    for k in data:
        mod = __import__(DATA_MODS[k])
        mod.patch(d, log=log or (lambda *a: None))
    sheet = sh["skill"]
    lines = sheet["lines"]
    ids = [l["id"] for l in lines]
    if any(s["title"] == GROUP_TITLE for s in sheet["separators"]):
        raise SystemExit("separator %s already exists in data.cdb" % GROUP_TITLE)
    for k, sk in enumerate(skills):
        if sk["id"] in ids:
            raise SystemExit("skill %s already exists in data.cdb" % sk["id"])
        ref = lines[ids.index(sk["icon_from"])]
        lines.append({"id": sk["id"], "name": sk["en"][0], "desc": sk["en"][1], "mode": sk["mode"], "range": {},
                       # "script" must be a string: battle init runs the skill script, null breaks battle loading
                       "props": {}, "script": sk.get("script", ""), "notes": "modpack level 18", "icon": dict(ref["icon"]), "iconeDone": True,
                       "done": 2})
        if k == 0:  # new last group starting at the first of our skills
            sheet["separators"].append({"title": GROUP_TITLE, "id": sk["id"]})
    n = {sk["id"]: 0 for sk in skills}
    # A unit's skill tree is the union of the trees of its class and of every valid class upgrade
    # (st.unit.UnitClassData.iterUpgradeSkills / isValidClassUpgrade): all WarHorse-category classes for a war horse,
    # classes with the same first weapon type otherwise. A skill added to several classes of one such family shows
    # up several times in one tree row (war horse: WarHorse + WarHorseMedium + WarHorseHeavy -> 3x Elite, seen in game
    # 2026-12-20), so each family gets the skill once, in its root class (no parentCategory) when there is one.
    by_id = {c["id"]: c for c in sh["unitClass"]["lines"]}

    def family(c):
        x, seen = c, set()
        while x is not None and x["id"] not in seen:
            if x["id"] == "WarHorse":
                return "horse"
            seen.add(x["id"])
            x = by_id.get((x.get("props") or {}).get("parentCategory"))
        w = c.get("weaponTypes") or []
        return ("wp", w[0].get("wp")) if w and w[0].get("wp") else ("class", c["id"])

    trees = []
    for c in sh["unitClass"]["lines"]:
        lv = [b.get("minLevel") or 0 for b in c.get("baseSkills") or []]
        if lv and max(lv) >= TREE_MIN:
            trees.append(c)
    trees.sort(key=lambda c: 1 if (c.get("props") or {}).get("parentCategory") else 0)  # roots first (stable)
    given = set()  # (skill, family)
    for c in trees:
        bs = c.get("baseSkills")
        for sk in skills:
            key = (sk["id"], family(c))
            if key in given or not CLASS_FILTERS[sk.get("classes")](c) or any(b.get("skill") == sk["id"] for b in bs):
                continue
            given.add(key)
            bs.append({"skill": sk["id"], "minLevel": MIN_LEVEL})
            n[sk["id"]] += 1
    for sk in skills:
        if not n[sk["id"]]:
            raise SystemExit("skill %s: no unit class to put it in" % sk["id"])
    out = json.dumps(d, ensure_ascii=False, indent="\t").encode("utf8")
    return out, n


def patch_lang(raw, lang, skills):
    s = raw.decode("utf8")
    tag = '<sheet name="skill">'
    i = s.index(tag) + len(tag)
    entries = "".join("\n        <%s>\n            <name>%s</name>\n            <desc>%s</desc>\n        </%s>"
                      % (sk["id"], sk[lang][0], sk[lang][1], sk["id"]) for sk in skills)
    return (s[:i] + entries + s[i:]).encode("utf8")


def cdb_sha1(game, skills, data=()):
    """sha1 (hex) of the data.cdb that res1.pak will contain - the game compares it in $Main.setLang"""
    import hashlib
    cdb, _ = patch_cdb(read_files(game + "/res.pak", ["data.cdb"])["data.cdb"], skills, data)
    return hashlib.sha1(cdb).hexdigest()


def build(game, out, skills=None, data=None):
    skills = ALL_SKILLS if skills is None else skills
    data = list(DATA_MODS) if data is None else data
    names = ["data.cdb", "lang/export_ru.xml", "lang/export_en.xml"]
    src = read_files(game + "/res.pak", names)
    cdb, n = patch_cdb(src["data.cdb"], skills, data, log=print)
    files = {"data.cdb": cdb,
             "lang/export_ru.xml": patch_lang(src["lang/export_ru.xml"], "ru", skills),
             "lang/export_en.xml": patch_lang(src["lang/export_en.xml"], "en", skills)}
    write_pak(out, files)
    # sanity: read back
    back = read_files(out, names)
    assert back["data.cdb"] == cdb
    json.loads(back["data.cdb"].decode("utf8"))
    print("res1: %s written, level-18 template %s: %s; data mods: %s"
          % (rel(out), GROUP_TITLE, ", ".join("%s in %d unit classes" % (s["id"], n[s["id"]]) for s in skills) or "-",
             ", ".join(data) or "-"))


import hashlib
import os

MOD_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(MOD_DIR, "respak.json")


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def _ours(pak):
    if not os.path.exists(pak):
        return None
    if os.path.exists(STATE):
        st = json.load(open(STATE, encoding="utf8"))
        if st.get("sha256") == _sha(pak):
            return True
    return False


def remove(game):
    pak = os.path.join(game, "res1.pak")
    o = _ours(pak)
    if o is None:
        return
    if not o:
        print(tr("WARNING: res1.pak не от модпака, не трогаю", 'WARNING: res1.pak is not from the modpack, leaving it'))
        return
    os.remove(pak)
    os.remove(STATE)
    print(tr("levels: res1.pak удален", 'levels: res1.pak removed'))


def sync(game):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import patch
    on = patch.read_mods(quiet=True)
    pak = os.path.join(game, "res1.pak")
    skills = enabled_skills(on)
    data = enabled_data(on)
    if not skills and not data:
        remove(game)
        return
    if _ours(pak) is False:
        print(tr("WARNING: в папке игры есть чужой res1.pak - навыки 18 уровня и мод копий не установлены", 'WARNING: the game folder has a foreign res1.pak - level-18 skills and the lance mod are not installed'))
        return
    tmp = pak + ".new"
    build(game, tmp, skills, data)
    os.replace(tmp, pak)
    json.dump({"sha256": _sha(pak)}, open(STATE, "w", encoding="utf8"))


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "build":
        build(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 3 and sys.argv[1] == "sync":
        sync(sys.argv[2])
    elif len(sys.argv) == 3 and sys.argv[1] == "remove":
        remove(sys.argv[2])
    else:
        raise SystemExit(__doc__)
