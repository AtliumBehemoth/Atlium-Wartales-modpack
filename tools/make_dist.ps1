# Builds two archives (all mods; which ones get installed is set in mods.ini):
#   dist\Atlium-Wartales-modpack_ru.zip - Russian texts (mods.ini, README, installer, autobattle window)
#   dist\Atlium-Wartales-modpack.zip    - English texts (mods.en.ini -> mods.ini, README.en.txt -> README.txt)
# Layout inside each zip:  Atlium_Wartales_modpack\{install.bat, uninstall.bat, mods.ini, README.txt, tools\*, python\*}
# The user extracts it into the Wartales game folder and runs Atlium_Wartales_modpack\install.bat.
$ErrorActionPreference = 'Stop'
$mod = Split-Path -Parent $PSScriptRoot
$ver = (Select-String -Path (Join-Path $PSScriptRoot 'patch.py') -Pattern 'MOD_VERSION = "(.+)"').Matches[0].Groups[1].Value
$dist = Join-Path $mod 'dist'
$stage = Join-Path $dist 'stage'
$root = Join-Path $stage 'Atlium_Wartales_modpack'
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force (Join-Path $root 'tools') | Out-Null

Copy-Item (Join-Path $mod 'install.bat'), (Join-Path $mod 'uninstall.bat') $root
foreach ($f in 'patch.py', 'i18n.py', 'hlasm.py', 'mod_autobattle.py', 'mod_shops.py', 'mod_levels.py', 'mod_horse.py', 'mod_lance.py', 'mod_patrols.py', 'mod_formation.py', 'respak.py', 'install.ps1', 'uninstall.ps1', 'jitcheck.ps1') {
    Copy-Item (Join-Path $PSScriptRoot $f) (Join-Path $root 'tools')
}

# portable Python = local CPython 3.12 install minus dev/test/gui parts + crashlink (patched for v7)
$base = & (Join-Path $mod '.venv\Scripts\python.exe') -c "import sys; print(sys.base_prefix)"
$py = Join-Path $root 'python'
$exclude = @('Lib\test', 'Lib\idlelib', 'Lib\tkinter', 'Lib\turtledemo', 'Lib\ensurepip', 'Lib\site-packages',
             'Lib\lib2to3', 'Lib\pydoc_data', 'tcl', 'Tools', 'Doc', 'include', 'libs', 'Scripts', 'share')
robocopy $base $py /E /NFL /NDL /NJH /NJS /NP /XD __pycache__ ($exclude | ForEach-Object { Join-Path $base $_ }) | Out-Null
New-Item -ItemType Directory -Force (Join-Path $py 'Lib\site-packages') | Out-Null
$sp = Join-Path $mod '.venv\Lib\site-packages'
robocopy (Join-Path $sp 'crashlink') (Join-Path $py 'Lib\site-packages\crashlink') /E /NFL /NDL /NJH /NJS /NP /XD __pycache__ /XF core.py.bak | Out-Null
Get-ChildItem $sp -Directory -Filter 'crashlink-*.dist-info' | ForEach-Object {
    robocopy $_.FullName (Join-Path $py "Lib\site-packages\$($_.Name)") /E /NFL /NDL /NJH /NJS /NP | Out-Null
}
# sanity: the portable interpreter must import crashlink with the v7 patch
$check = & (Join-Path $py 'python.exe') -I -c "import crashlink.core as c; print('v7' if '_HL_VERSION' in open(c.__file__,encoding='utf8').read() else 'NOV7')"
if ($check -ne 'v7') { throw "portable python check failed: $check" }

Get-ChildItem $dist -Filter '*.zip' | ForEach-Object {
    try { Remove-Item $_.FullName -Force -ErrorAction Stop }
    catch { Write-Warning "old archive $($_.TargetObject) is in use (open elsewhere?), left in place" }
}
foreach ($v in @(@{ zip = 'Atlium-Wartales-modpack_ru.zip'; ini = 'mods.ini'; readme = 'README.txt' },
                 @{ zip = 'Atlium-Wartales-modpack.zip';    ini = 'mods.en.ini'; readme = 'README.en.txt' })) {
    Copy-Item (Join-Path $mod $v.ini) (Join-Path $root 'mods.ini') -Force
    Copy-Item (Join-Path $PSScriptRoot $v.readme) (Join-Path $root 'README.txt') -Force
    $zip = Join-Path $dist $v.zip
    Compress-Archive -Path $root -DestinationPath $zip -CompressionLevel Optimal
    $size = [math]::Round((Get-Item $zip).Length / 1MB, 1)
    Write-Host "OK: $zip ($size MB), version $ver"
}
Remove-Item $stage -Recurse -Force
