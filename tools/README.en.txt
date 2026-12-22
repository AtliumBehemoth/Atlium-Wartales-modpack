ATLIUM WARTALES MODPACK, version 1.29
=====================================
Nine mods, each turned on separately in Atlium_Wartales_modpack\mods.ini
(1 = on, 0 = off):
  1. autobattle          - "Autobattle" button
  2. autobattle_captures - captures in autobattle (needs mod 1)
  3. shops               - shops: more goods (shops_multiply, default x4)
                           and a daily restock
  4. levels              - max level 20, gear level at most 15
  5. perk18              - "Elite" skill at level 18 (needs mod 4)
  6. horse18             - pony skill "Tireless Steed" at level 18 (needs mod 4)
  7. lance_str           - lances and mounted combat use Strength instead of Dexterity
  8. patrols             - guard patrols while the troop is wanted (wanted_patrols, default 25)
  9. formation           - troop placement at battle start in the companions list order
All are on by default. To change the set: close the game, edit mods.ini (with Notepad)
and run install.bat again. The key `language` (en / ru) selects the language of the
installer messages and of the autobattle window.


1-2. AUTOBATTLE
---------------
In battle an "Autobattle" button appears on the skill bar (bottom right, next to the
retreat button). It resolves the battle instantly by the strength of both sides:

  unit h = (HP + Armor * 100 / (100 - Defense%)) * (1 + 0.2 * buffs) / (1 + 0.2 * debuffs)
           Defense is capped at 90%
  unit d = (Strength + Dexterity) * (level < 3 ? 1 : level / 3) * level-12+ multiplier
           level-12+ multiplier: x2 if a feat is learnt (hexagon in the tree), otherwise x1.3
  d and h are summed per side; expected reinforcements give their side x1.3
  r1 = d1 - h2, r2 = d2 - h1; if one of them is below 0, both get the amount that brings
  the smaller one to 0 (the sides' damage + health totals are compared)
  Usually r2 = 0 after the shift, and the outcome depends on r1 as a share of h2:
    50% and more - Easy victory, 20-50% - Victory, 10-20% - Hard fight,
    3-10% - Critical fight, 0 to 3% (0 included) - Defeat

Outcomes:
  Easy victory    - victory without losses
  Victory         - 10% armor durability damage to some units
  Medium fight    - 20% armor damage, some units get an injury
  Hard fight      - 40% armor damage, injuries more often, each unit dies with a 10% chance
                    (asks for confirmation)
  Critical fight  - 80% armor damage, half of the units get an injury (asks for confirmation)
  Defeat          - autobattle is not available, play the battle yourself

Captures - mod 2 (outcomes Easy victory, Victory, Medium fight):
  - with a Rope - 50% chance to capture 1 animal, the rope is used up;
  - with Chains - 50% chance to capture 1 human, the chains are used up.
  Only those the game allows to be captured (the Skilled and Noble statuses and some
  battles forbid it). If the enemy Leader qualifies, it is captured, otherwise a random
  qualifying enemy. One battle can give both an animal and a human.
  - If the troop already has max_prisoners prisoners or more (mods.ini, default 8;
    captures of the same battle count too), the auto-capture is skipped - this is
    written to last_applied.txt. 0 = no auto-capture.

After an autobattle the game's usual result screen opens (experience, loot, prisoners).
The detailed calculation per unit is written to Atlium_Wartales_modpack\last_battle.txt,
what exactly was applied - to Atlium_Wartales_modpack\last_applied.txt.


INSTALLATION
------------
Needed: Windows, Wartales from Steam. No need to install Python - it is inside the mod.

1. Close the game.
2. Extract the archive right into the game folder, so that you get:
     ...\steamapps\common\Wartales\Atlium_Wartales_modpack\install.bat
   (Game folder: Steam -> Library -> Wartales -> gear -> Manage -> Browse local files.)
3. Double-click Atlium_Wartales_modpack\install.bat.
   The installer:
     - saves the originals of hlboot.dat and sdlboot.dat to Atlium_Wartales_modpack\backup\;
     - patches both files (the "DirectX" and "OpenGL" launch options);
     - checks every patched file with the game's own compiler. If something is wrong
       the original stays in place and the window shows the error.
   A game window may flash for a second during the check - that is normal.
   If an older version of the modpack is installed in the _autobattle_mod folder, the
   installer takes over its backups of the originals; that old folder can then be deleted.
4. Start the game as usual through Steam.

Check: after the game starts, the file Atlium_Wartales_modpack\loaded.txt appears
with the text "modpack 1.29 loaded".
The installer lists the enabled mods at the top of its window.


REMOVAL
-------
Close the game and run Atlium_Wartales_modpack\uninstall.bat - the original files are
restored from the backup. Another way: Steam -> Wartales -> Properties ->
Installed Files -> "Verify integrity of game files".


AFTER A GAME UPDATE
-------------------
When Steam updates the game it replaces hlboot.dat/sdlboot.dat and the mod is gone.
Just run install.bat again - the mod goes onto the new game version (it finds the
functions it needs by name). If the game crashes after an update, run uninstall.bat
and tell the author.


CO-OP
-----
- The modpack must be installed for BOTH players, the same version with the same
  mods.ini (the same set of mods).
- In this version only the HOST (who created the game) can apply an autobattle.
  For the second player the button shows a message about it. The second player sees
  the result (deaths, wear, end of the battle) through the game's normal sync.
- The mod does not change the game version, so lobbies see each other as usual.


IMPORTANT
---------
- This is an unofficial mod. It changes the game files on your computer (backups are
  kept). No game files are distributed in the archive - the patch is applied to your
  own copy.
- An autobattle result is applied for real: units can die. If in doubt, save before
  the battle.
- Inside: portable Python 3.12 (PSF license, file python\LICENSE.txt) and the
  crashlink 0.0.10 library (MIT) adapted to HashLink v7 bytecode.


3. SHOPS
--------
- At stationary merchants (towns, taverns, arenas, castles, outposts, trading posts;
  for outpost stalls these are the goods of the regions on the trade routes) the
  amount of consumables and materials is multiplied by shops_multiply from mods.ini
  (default 4; whole number, below 1 = 1, above 1000 = 1000). Weapons, armor, helmets,
  shields, tools and blueprints are unchanged.
- Full restock of the goods at every new in-game day (checked when you open the trade).
  Caravans and merchants met on the world map, chests, caches, resources on the map
  (iron, wood, fishing and so on) and quest rewards are not affected.


4. LEVELS
---------
- Max unit level 20 (instead of 15). The experience to the next level keeps the game's
  +100 step: 15->16 2880, 16->17 2980, 17->18 3080, 18->19 3180, 19->20 3280.
- Gear level at most 15 (for everyone, enemies too).
- No-scaling enemy mode: enemy level cap by region
  (near regions 12, middle 15, far 18; champions and bosses up to 20).
- Level-18 skill tier (group Level18): the mod prepares a place for level-18 skills in
  the trees of all classes, and other mods put their skills there (now mod 5 - "Elite"
  and mod 6 - "Tireless Steed"). The skills and their texts live in the file res1.pak in
  the game folder: the installer builds it from the game's res.pak and deletes it if no
  level-18 skill is on and mod 7 is off. A foreign res1.pak is never touched. After a
  game update be sure to run install.bat again.
- If a save has units above level 15, it may not load after this mod is turned off or
  the modpack is removed.


5. "ELITE" SKILL (LEVEL 18)
---------------------------
- Once per battle, right after its own turn, the unit takes another turn. It costs no
  valor and no action points.
- Player units: at level 18 a learning point appears; "Elite" is learnt in the skill
  tree (every class, animal, ghost, insect and horse has it).
- Ordinary NPCs of level 18 and above get it automatically. Bosses, champions (arena
  ones too) and unique units - never.
- Built into the level-18 skill tier of mod 4, so it works only together with it.


6. PONY SKILL "TIRELESS STEED" (LEVEL 18)
-----------------------------------------
- Passive skill (circle) in the pony tree at level 18 (the DLC war horses do not get it).
- Every pony with this skill lowers by another per_horse_less_tired % (in mods.ini,
  default 10%) the fatigue already reduced by all other bonuses (food, banners, skills;
  the game itself caps those at 90%). Stacks for every such pony, the total reduction is
  at most 99%. The skill description in the game shows the same number.
- Example at 5%: an action costs 50 fatigue, the game's bonuses (90%) bring it to 5,
  4 ponies with the skill (-20%) bring it to 4.
- Built into the level-18 skill tier of mod 4, so it works only together with it.


7. LANCES AND MOUNTED COMBAT FROM STRENGTH
-----------------------------------------
- All cavalry lances ("Lance": ordinary, crafted, faction, legendary) give Strength
  instead of Dexterity, with the same numbers (+6 and growth per level).
- Every mounted-combat skill that scaled damage with Dexterity scales it with Strength:
  lance attacks (previously Dexterity or the higher of Strength and Dexterity),
  "Exalted Charge" (skill "Supreme Breakthrough", previously Strength + Dexterity), the
  rider branch attacks "Strategic Strike", "Defensive Strike", "Savage Sanction".
- Stats on horseback: the game adds a rider share and a horse share. The mod sets the
  shares (the same for the rider and the horse):
      stat           rider     horse     (game)
      Strength       0.2       1         same
      Dexterity      1         0.2       same
      Constitution   0.2       1         same
      Willpower      1         0.2       same
      Crit           1         0.2       1 / 0.15
      Movement       0.2       1         0.15 / 1
  The shares multiply the full stats with equipment: the rider's Strength with the lance
  x 0.2 plus the horse's own Strength x 1. In the game a share other than 1 took the base
  stat without equipment.
- The champion knights Gwenna and Salaman (own classes with a lance) have Strength and
  Dexterity growth swapped. The "Horseman" specialization and its branches have no stats
  of their own - unchanged.
- Changes the game data (file res1.pak) and the mounted stat calculation (hlboot/sdlboot),
  works without mod 4 too.


8. PATROLS WHILE WANTED
-----------------------
- In the game there are at most 5 + wanted level guard patrols on the roads (10 + level
  in a town), i.e. at most 10 while wanted (15 in a town).
- While the troop is wanted the limit = wanted_patrols from mods.ini (0-100, default 25).
  Not wanted - everything as in the game. 0 = no new patrols appear while wanted.
- While the troop is wanted, patrols appear wanted_patrols_spawn_speed times as often
  (default 3; 1 = as in the game).
- Where a patrol appears: the game looks for a point on a near road 100-300 from the
  troop, off screen and at least 150 from another patrol; if there is no such point the
  attempt fails. While wanted the mod relaxes this: at least wanted_patrols_min_distance
  (80) from the troop, at least wanted_patrols_spacing (50) from each other, and with
  wanted_patrols_spawn_visible = 1 patrols may also appear in the visible part of the screen.
- A patrol that appears does not search for the troop: it walks its road and starts the
  chase only if the troop is within its aggro radius (20-50 while wanted, by level).
- Besides the total limit the game has places on the roads: patrols appear only on roads
  near the troop (within 130) that allow them, 1 per road. While the troop is wanted the
  mod allows up to wanted_patrols_per_road (default 3) patrols on such a road. With
  wanted_patrols_any_road = 1 (default) patrols may also appear while wanted on near roads
  where the game does not put them (forest paths and so on), also up to
  wanted_patrols_per_road per road. Caravans, merchants, convoys and other groups are not
  affected: neither their limit, nor places, nor rate change.


9. TROOP PLACEMENT IN BATTLE
----------------------------
- In the game the troop's units are put on the battle start places in random order.
- The mod keeps the places the game prepared (occupied and empty - a unit can be moved
  to an empty one before the battle) and finds islands among them: places linked by
  neighbours whose centres are at most formation_link_cells cells apart, inclusive
  (default 8 = 4 units between centres; the game puts neighbouring places 5-7 cells apart).
- The order of the units is exactly the one in the "Companions" panel (it can be changed
  by dragging); units not listed there go last.
- The mod takes all units off and deals the places in list order (left, top to bottom):
  first the biggest island is filled completely, then the next one by size (equal ones -
  in the game's order). The centre of an island is the centre of the places' graph: the
  place whose longest path over neighbours to another place of the island is the shortest.
  Inside a round island - in a spiral from that centre, inside an elongated one (about
  twice as long as wide) - from one end to the other; neighbours in the list stand next
  to each other. The remaining places stay empty.
- After every battle Atlium_Wartales_modpack\last_formation.txt tells what the mod saw:
  number of places, distances to the nearest neighbour, island sizes and the result.
- No islands (all places single) - the game's placement.
- Enemies, neutrals and allied NPCs are placed as in the game.
- Archers and crossbowmen no longer necessarily stand behind - the list order decides.
