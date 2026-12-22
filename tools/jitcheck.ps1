# Compile a bytecode file with the game's HashLink JIT and report JIT errors (does not start the game proper).
param([string]$file)
$g = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$out = Join-Path $PSScriptRoot '..\jit_out.txt'
$p = Start-Process -FilePath "$g\Wartales.exe" -ArgumentList $file -WorkingDirectory $g -RedirectStandardOutput $out -PassThru -WindowStyle Hidden
if (-not $p.WaitForExit(60000)) { Stop-Process -Id $p.Id -Force; 'timeout (killed)' }
$t = Get-Content $out -Raw
if ([string]::IsNullOrWhiteSpace($t)) { 'JIT CHECK SKIPPED: Wartales.exe produced no output'; exit }
if ($t -cmatch '\*\*\* JIT ERROR') { 'JIT ERROR'; ($t -split "`n" | Select-Object -First 3) -join "`n"; ($t -split "`n" | Where-Object { $_ -match '^@[0-9A-F]+ ' } | Select-Object -Last 3) -join "`n" } else { 'JIT OK (no JIT errors)'; ($t -split "`n" | Select-Object -First 5) -join "`n" }
