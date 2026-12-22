"""Language of the modpack texts (installer messages, autobattle window, last_battle.txt ...).

mods.ini, section [mods], key `language` = ru (default) or en. The English archive (Atlium-Wartales-modpack.zip,
make_dist.ps1 -Lang en) ships an English mods.ini with `language = en`. The game's own skill texts (respak.py)
always come in both languages from the game's lang files, so they do not depend on this.
"""
import os
import re


def _detect():
    ini = os.environ.get("MODPACK_INI") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                         "mods.ini")
    try:
        raw = open(ini, "rb").read()
    except OSError:
        return "ru"
    for enc in ("utf-8-sig", "cp1251"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        return "ru"
    m = re.search(r"^\s*language\s*=\s*([A-Za-z]+)", text, re.M)
    return "en" if m and m.group(1).lower().startswith("en") else "ru"


LANG = _detect()
# name of the modpack folder in the game folder (Atlium_Wartales_modpack in the archives, _autobattle_mod in the
# developer's install): the game writes its report files there, paths are relative to the game folder
MOD_FOLDER = os.path.basename(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GAME_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def rel(path):
    """a path for messages: relative to the game folder (no absolute paths in what the player sees)"""
    try:
        return os.path.relpath(os.path.abspath(path), GAME_DIR)
    except ValueError:  # another drive
        return os.path.basename(path)


def tr(ru, en):
    """the text in the modpack language"""
    return en if LANG == "en" else ru
