# public-privacy.ps1 — audit the tracked tree before making the repo public.
#
# group/ is gitignored, so it is not scanned. Exact private values (real IP,
# machine name, account names) come from group/privacy.local.json; without
# that file only generic patterns run.
#
# Output is redacted: file:line [rule], never the matched text, so CI logs do
# not leak the very values being checked.
#
# Usage:
#   powershell -File tools\public-privacy.ps1
#   powershell -File tools\public-privacy.ps1 -WarnOnly
param(
    [string]$Config,
    [switch]$WarnOnly
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
if (-not $Config) { $Config = Join-Path $root 'group\privacy.local.json' }

$rules = @(
    @{ Name = 'rfc1918-10'; Pattern = '(?<!\d)10\.\d{1,3}\.\d{1,3}\.\d{1,3}(?!\d)' },
    @{ Name = 'rfc1918-192'; Pattern = '(?<!\d)192\.168\.\d{1,3}\.\d{1,3}(?!\d)' },
    @{ Name = 'rfc1918-172'; Pattern = '(?<!\d)172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}(?!\d)' },
    @{ Name = 'email'; Pattern = '[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+' },
    @{ Name = 'private-key'; Pattern = '-----BEGIN [A-Z ]*PRIVATE KEY-----' },
    @{ Name = 'ssh-public-key'; Pattern = '(?:ssh-(?:ed25519|rsa|dss)|ecdsa-sha2-[a-z0-9-]+) AAAA[0-9A-Za-z+/=]{20,}' },
    @{ Name = 'windows-user-path'; Pattern = '[A-Za-z]:[\\/]+Users[\\/]+(?!Public\b|Default\b)[A-Za-z][A-Za-z0-9_.-]*' },
    @{ Name = 'data-dir'; Pattern = 'Data and cod[e]' },
    @{ Name = 'hostname-prefix'; Pattern = '\bDESKTOP-[A-Z0-9]{4,}\b' },
    @{ Name = 'password-literal'; Pattern = '(?i)(?:vpnpassword|password|passwd)\s*[=:]\s*["''][^"'']{3,}["'']' },
    @{ Name = 'long-base64'; Pattern = '[A-Za-z0-9+/]{80,}={0,2}' }
)

if (Test-Path -LiteralPath $Config) {
    try {
        $cfg = Get-Content -LiteralPath $Config -Raw -Encoding UTF8 | ConvertFrom-Json
        $n = 0
        foreach ($p in @($cfg.literal_patterns)) {
            if (-not $p) { continue }
            $s = [string]$p
            if ($s -match '^<.*>$') { continue }
            $n++
            $rules += @{ Name = ("private-{0}" -f $n); Pattern = $s }
        }
        Write-Host ("[i] loaded {0} private pattern(s) from {1}" -f $n, $Config)
    }
    catch {
        Write-Warning ("cannot read {0}: {1}" -f $Config, $_.Exception.Message)
    }
}
else {
    Write-Warning ("no {0}; running generic rules only" -f $Config)
}

# Tracked + untracked-but-not-ignored: audit new files before they are committed.
# group/ is gitignored, so its real values never enter this list.
$tracked = @(& git -C $root ls-files --cached --others --exclude-standard)
$blockers = 0
$privateDocHits = 0
$files = 0

foreach ($rel in $tracked) {
    # The scanner's own generic patterns are not data; skip to avoid self-hits.
    if ($rel -eq 'tools/public-privacy.ps1') { continue }
    $full = Join-Path $root ($rel -replace '/', '\')
    if (-not (Test-Path -LiteralPath $full)) { continue }

    $bytes = [System.IO.File]::ReadAllBytes($full)
    $binary = $false
    for ($i = 0; $i -lt [Math]::Min($bytes.Length, 8000); $i++) {
        if ($bytes[$i] -eq 0) { $binary = $true; break }
    }
    if ($binary) { continue }

    $files++
    $isPrivateDoc = ($rel -match '^docs/ops/')
    $lines = [System.IO.File]::ReadAllText($full) -split "`r?`n"
    for ($li = 0; $li -lt $lines.Count; $li++) {
        $line = $lines[$li]
        foreach ($rule in $rules) {
            # Case-sensitive: hostname rule DESKTOP-... must not match
            # lowercase paths like docker-desktop-data. Inline (?i) stays opt-in.
            if (-not [regex]::IsMatch($line, $rule.Pattern)) { continue }
            # Public SSH URLs are not personal email addresses.
            if ($rule.Name -eq 'email' -and $line -match 'git@github\.com') { continue }
            # npm lockfiles carry sha512 integrity digests (long base64 by design).
            # They are public registry hashes, not secrets.
            if ($rule.Name -eq 'long-base64' -and $rel -match '(^|/)package-lock\.json$') { continue }
            if ($isPrivateDoc) {
                Write-Host ("[PRIVATE-DOC] {0}:{1} [{2}]" -f $rel, ($li + 1), $rule.Name)
                $privateDocHits++
            }
            else {
                Write-Host ("[BLOCK] {0}:{1} [{2}]" -f $rel, ($li + 1), $rule.Name)
                $blockers++
            }
            break
        }
    }
}

Write-Host ''
Write-Host ("=== public-privacy: {0} blockers, {1} private-doc hits, {2} text files ===" -f $blockers, $privateDocHits, $files)
Write-Host 'docs/ops/ 是历史私有文档路径，已迁入 group/ops/；不应再出现在主仓库。'

if ($WarnOnly) { exit 0 }
exit [Math]::Min($blockers, 250)
