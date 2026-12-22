# Autobattle mod installer: backs up and patches BOTH game bytecode files
# (hlboot.dat = "Wartales (DirectX)", sdlboot.dat = "Wartales (OpenGL)").
# Works on any game version (hooks are found by name); warnings are printed if
# something could not be patched. Use uninstall.bat to restore the originals.
$ErrorActionPreference = 'Stop'
$mod   = Split-Path -Parent $PSScriptRoot
$game  = Split-Path -Parent $mod
$bdir  = Join-Path $mod 'backup'
$state = Join-Path $mod 'state.json'
# portable Python shipped with the mod package, or the developer venv
$py    = Join-Path $mod 'python\python.exe'
if (-not (Test-Path $py)) { $py = Join-Path $mod '.venv\Scripts\python.exe' }
$files = @('hlboot.dat', 'sdlboot.dat')

# language of the messages: mods.ini [mods] language = ru / en (English archive)
$lang = 'ru'
$ini = Join-Path $mod 'mods.ini'
if (Test-Path $ini) { if ((Get-Content $ini -Encoding UTF8 -Raw) -match '(?m)^\s*language\s*=\s*en') { $lang = 'en' } }
function T($ru, $en) { if ($lang -eq 'en') { $en } else { $ru } }
function Get-Sha($p) { (Get-FileHash -Algorithm SHA256 $p).Hash }

if (Get-Process -Name 'Wartales' -ErrorAction SilentlyContinue) {
    Write-Host (T 'Закройте Wartales перед установкой мода.' 'Close Wartales before installing the mod.') -ForegroundColor Red; exit 1
}
if (-not (Test-Path $py)) {
    Write-Host (T "Не найден Python окружения мода: $((Split-Path -Leaf $mod))\python\python.exe" "The mod's Python was not found: $((Split-Path -Leaf $mod))\python\python.exe") -ForegroundColor Red; exit 1
}
New-Item -ItemType Directory -Force $bdir | Out-Null

# migrate an install made from another modpack folder (the folder was renamed _autobattle_mod -> Atlium_Wartales_modpack):
# without its backups the already patched game files would be taken as the originals and patched twice
if (-not (Test-Path $state)) {
    foreach ($name in @('_autobattle_mod', 'Atlium_Wartales_modpack')) {
        $od = Join-Path $game $name
        if ($od -eq $mod -or -not (Test-Path (Join-Path $od 'state.json'))) { continue }
        Write-Host (T "Найдена прежняя установка в $name, переношу резервные копии оригиналов." "Found the previous install in $name, taking over its backups of the originals.") -ForegroundColor Yellow
        if (Test-Path (Join-Path $od 'backup')) { Copy-Item (Join-Path $od 'backup\*') $bdir -Force }
        Copy-Item (Join-Path $od 'state.json') $state -Force
        if (Test-Path (Join-Path $od 'respak.json')) { Copy-Item (Join-Path $od 'respak.json') (Join-Path $mod 'respak.json') -Force }
        Rename-Item (Join-Path $od 'state.json') 'state.json.moved' -Force
        Write-Host (T "Старую папку $name после установки можно удалить." "The old folder $name can be deleted after the install.") -ForegroundColor Yellow
        break
    }
}

$old = @{}
if (Test-Path $state) {
    $j = Get-Content $state -Raw | ConvertFrom-Json
    if ($j.files) { foreach ($p in $j.files.PSObject.Properties) { $old[$p.Name] = $p.Value } }
    elseif ($j.patched_sha) { $old['hlboot.dat'] = $j }   # state from mod 0.1 (hlboot only)
}

$new = [ordered]@{}
$env:PYTHONIOENCODING = 'utf-8'
foreach ($f in $files) {
    $boot = Join-Path $game $f
    if (-not (Test-Path $boot)) { Write-Host (T "Нет файла $f, пропускаю." "No file $f, skipping."); continue }
    $orig = Join-Path $bdir "$f.orig"
    $tmp  = Join-Path $mod "$f.new"
    $cur  = Get-Sha $boot
    $st   = $old[$f]
    Write-Host "--- $f ---"
    if ($st -and $cur -eq $st.patched_sha) {
        Write-Host (T 'Уже пропатчен, переустанавливаю из резервной копии.' 'Already patched, reinstalling from the backup.')
        if ((Get-Sha $orig) -ne $st.orig_sha) { Write-Host (T "Резервная копия $f повреждена, пропускаю." "The backup of $f is damaged, skipping.") -ForegroundColor Red; continue }
    } else {
        if ((Test-Path $orig) -and ((Get-Sha $orig) -ne $cur)) {
            Copy-Item $orig "$orig.prev" -Force
            Write-Host (T "Другая версия игры: старая копия сохранена как backup\$f.orig.prev" "Another game version: the old copy is kept as backup\$f.orig.prev")
        }
        Copy-Item $boot $orig -Force
        Write-Host (T "Оригинал сохранён: backup\$f.orig" "Original saved: backup\$f.orig")
    }
    & $py (Join-Path $PSScriptRoot 'patch.py') $orig $tmp
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $tmp)) {
        Write-Host (T "Патч $f не удался, файл игры не изменён." "Patching $f failed, the game file is unchanged.") -ForegroundColor Red
        if (Test-Path $tmp) { Remove-Item $tmp -Force }
        if ($st) { $new[$f] = $st }
        continue
    }
    # compile-check the patched file with the game's own HashLink JIT before installing it
    $jit = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'jitcheck.ps1') ((Split-Path -Leaf $mod) + "\$f.new")
    if (($jit | Out-String) -cmatch '\*\*\* JIT ERROR') {
        Write-Host (T "Пропатченный $f не проходит компиляцию JIT, оставляю оригинал:" "The patched $f does not pass the JIT compiler, keeping the original:") -ForegroundColor Red
        $jit | Select-Object -First 6 | ForEach-Object { Write-Host "  $_" }
        Remove-Item $tmp -Force
        Copy-Item $orig $boot -Force
        continue
    }
    if (($jit | Out-String) -cmatch 'JIT CHECK SKIPPED') { Write-Host (T 'Предупреждение: проверку компилятором игры выполнить не удалось, устанавливаю без нее.' 'Warning: the game compiler check could not run, installing without it.') -ForegroundColor Yellow }
    Move-Item $tmp $boot -Force
    $new[$f] = [ordered]@{ orig_sha = (Get-Sha $orig); patched_sha = (Get-Sha $boot) }
}
# res1.pak with the "Elite" skill (mod 5 perk18): built from the game's res.pak, removed when the mod is off
& $py (Join-Path $PSScriptRoot 'respak.py') sync $game
if ($LASTEXITCODE -ne 0) { Write-Host (T 'Не удалось собрать res1.pak (навык Элита).' 'Could not build res1.pak (level-18 skills, lance mod).') -ForegroundColor Red }
@{ files = $new; installed = (Get-Date).ToString('s') } | ConvertTo-Json -Depth 4 | Set-Content $state -Encoding UTF8
Write-Host (T 'Готово. Если игра будет падать, запустите uninstall.bat.' 'Done. If the game crashes, run uninstall.bat.') -ForegroundColor Green
