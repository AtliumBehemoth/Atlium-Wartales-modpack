# Atlium Wartales modpack

Source code of an unofficial modpack for the game Wartales. Nine mods, each turned on or off in `mods.ini`:
autobattle button, captures in autobattle, shop stock and restock, max level 20, level-18 "Elite" skill,
level-18 pony fatigue skill, lances from Strength, guard patrols while wanted, battle placement by the companions list.

Tested on game version v.1.0.49997. Full description: [English](tools/README.en.txt), [Russian](tools/README.txt).

## How it works

Everything here is plain-text Python and PowerShell; nothing needs compiling. No game files are included.
`install.bat` runs `tools/install.ps1`, which works on the player's own copy of the game:

1. backs up `hlboot.dat` and `sdlboot.dat` to the `backup` folder;
2. patches them (`tools/patch.py` and the `tools/mod_*.py` modules);
3. checks the result with the game's own JIT compiler (`tools/jitcheck.ps1`);
4. builds `res1.pak` from the game's `res.pak` (`tools/respak.py`).

`uninstall.bat` restores the originals.

## Third-party parts of the release archives

- CPython 3.12.10, 64-bit, from python.org (PSF license), without the tests, tkinter, IDLE and other unused folders.
- [crashlink](https://github.com/N3rdL0rd/crashlink) 0.0.10 from PyPI (MIT license) with
  `tools/crashlink-hashlink-v7.patch`, which adds support for HashLink bytecode version 7.

## Building the release archives

Needs Windows, Git and Python 3.12.10 (64-bit) from python.org. In PowerShell, in the root of this repository:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install crashlink==0.0.10
git apply --directory=.venv/Lib/site-packages tools/crashlink-hashlink-v7.patch
powershell -NoProfile -ExecutionPolicy Bypass -File tools\make_dist.ps1
```

The result is `dist\Atlium-Wartales-modpack.zip` (English) and `dist\Atlium-Wartales-modpack_ru.zip` (Russian).
