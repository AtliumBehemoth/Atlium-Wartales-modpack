# Autobattle mod uninstaller: restores original hlboot.dat / sdlboot.dat from backup.
$ErrorActionPreference = 'Stop'
$mod   = Split-Path -Parent $PSScriptRoot
$game  = Split-Path -Parent $mod
$bdir  = Join-Path $mod 'backup'
$state = Join-Path $mod 'state.json'

# language of the messages: mods.ini [mods] language = ru / en (English archive)
$lang = 'ru'
$ini = Join-Path $mod 'mods.ini'
if (Test-Path $ini) { if ((Get-Content $ini -Encoding UTF8 -Raw) -match '(?m)^\s*language\s*=\s*en') { $lang = 'en' } }
function T($ru, $en) { if ($lang -eq 'en') { $en } else { $ru } }
function Get-Sha($p) { (Get-FileHash -Algorithm SHA256 $p).Hash }

if (Get-Process -Name 'Wartales' -ErrorAction SilentlyContinue) {
    Write-Host (T 'Закройте Wartales перед удалением мода.' 'Close Wartales before removing the mod.') -ForegroundColor Red; exit 1
}
if (-not (Test-Path $state)) { Write-Host (T 'Мод не установлен (нет state.json).' 'The mod is not installed (no state.json).'); exit 0 }
$ini = Join-Path $mod 'mods.ini'
if ((Test-Path $ini) -and (Select-String -Path $ini -Pattern '^\s*levels\s*=\s*1' -Quiet)) {
    Write-Host (T 'ВНИМАНИЕ: включен мод уровней (levels). Если в сохранении есть бойцы выше 15 уровня,' 'WARNING: the levels mod is on. If a save has units above level 15,') -ForegroundColor Yellow
    Write-Host (T 'после удаления модов это сохранение может не загрузиться.' 'that save may not load after the mods are removed.') -ForegroundColor Yellow
    $a = Read-Host (T 'Удалить все моды? (y/n)' 'Remove all mods? (y/n)')
    if ($a -notmatch '^[yYдД]') { Write-Host (T 'Отменено.' 'Cancelled.'); exit 0 }
}
$j = Get-Content $state -Raw | ConvertFrom-Json
$entries = @{}
if ($j.files) { foreach ($p in $j.files.PSObject.Properties) { $entries[$p.Name] = $p.Value } }
elseif ($j.patched_sha) { $entries['hlboot.dat'] = $j }

$failed = $false
foreach ($f in $entries.Keys) {
    $st = $entries[$f]
    $boot = Join-Path $game $f
    $orig = Join-Path $bdir "$f.orig"
    if ((Get-Sha $boot) -ne $st.patched_sha) {
        # Steam replaced the file (update / integrity check): the mod is already gone.
        Write-Host (T "$f уже не пропатчен (вероятно, Steam обновил игру), не трогаю." "$f is no longer patched (Steam probably updated the game), leaving it.")
        continue
    }
    if ((Get-Sha $orig) -ne $st.orig_sha) {
        Write-Host (T "Резервная копия $f не совпадает. Восстановите файлы через проверку целостности в Steam." "The backup of $f does not match. Restore the files with Steam's integrity check.") -ForegroundColor Red
        $failed = $true; continue
    }
    Copy-Item $orig $boot -Force
    Write-Host (T "$f восстановлен." "$f restored.")
}
$py = Join-Path $mod 'python\python.exe'
if (-not (Test-Path $py)) { $py = Join-Path $mod '.venv\Scripts\python.exe' }
$env:PYTHONIOENCODING = 'utf-8'
if (Test-Path $py) { & $py (Join-Path $PSScriptRoot 'respak.py') remove $game }
if (-not $failed) { Remove-Item $state -Force }
Write-Host (T 'Мод удалён.' 'The mod is removed.') -ForegroundColor Green
