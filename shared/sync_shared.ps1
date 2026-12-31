# Sync shared Indie Atelier diagnostics modules into all 5 projects
$root = "C:\Users\David\_IndieAtelier\shared"
$pySrc = Join-Path $root "ia_diagnostics.py"
$ktSrc = Join-Path $root "ia_diagnostics_kt\IaDiagnosticsCore.kt"

# Python targets
$pyTargets = @(
    "C:\Users\David\_SingNote\SingNotePC\ia_diagnostics.py",
    "C:\Users\David\_Tiradia\TiradiaPC\ia_diagnostics.py",
    "C:\Users\David\_EasyStrings\engine\ia_diagnostics.py"
)
foreach ($t in $pyTargets) {
    Copy-Item $pySrc $t -Force
    Write-Host "Copied Python module -> $t"
}

# Kotlin targets
$ktTargets = @(
    "C:\Users\David\_Aji\pc-app\src\main\kotlin\com\indieatelier\diagnostics\IaDiagnosticsCore.kt",
    "C:\Users\David\_Aji\baduk-app\app\src\main\java\com\indieatelier\diagnostics\IaDiagnosticsCore.kt",
    "C:\Users\David\_Linguae\shared\src\commonMain\kotlin\com\indieatelier\diagnostics\IaDiagnosticsCore.kt",
    "C:\Users\David\_SingNote\KaraokePlayerAndroid\app\src\main\java\com\indieatelier\diagnostics\IaDiagnosticsCore.kt",
    "C:\Users\David\_Tiradia\app\src\main\java\com\indieatelier\diagnostics\IaDiagnosticsCore.kt"
)
foreach ($t in $ktTargets) {
    $dir = Split-Path $t -Parent
    if (!(Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    Copy-Item $ktSrc $t -Force
    Write-Host "Copied Kotlin module -> $t"
}
