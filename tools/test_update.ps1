# Builds an old copy of the app (0.0.1), lets it update itself, and checks the result.
# Without -Live, a small web server on this PC stands in for GitHub and offers the version in this checkout.
param([switch]$Live)
$ErrorActionPreference = "Stop"
$App = "Local Browser Agent"; $Dist = "Local Browser Agent"; $Spec = "browser_agent.spec"; $Iss = "installer/LocalBrowserAgent.iss"; $IssVar = "AppVer"
$VersionFile = "lba/about.py"; $Updater = "lba/updater.py"; $SetupGlob = "dist/Local-Browser-Agent-Setup.exe"; $ZipName = "Local-Browser-Agent-Windows.zip"
$Settings = '$env:LOCALAPPDATA\Local Browser Agent\config.json'; $PortableSettings = '$env:LOCALAPPDATA\Local Browser Agent\config.json'
$SettingsText = '{"server_mode":"remote","server_address":"KEEP ME","guide_done":["setup","type","run","watch","answer"]}'
$Keep = "KEEP ME"

$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (-not (Test-Path $iscc)) { choco install innosetup -y --no-progress | Out-Null }
$root = (Get-Location).Path
$verRe = '(?<=VERSION(?:__)? = "|__version__ = ")\d+\.\d+\.\d+'
$newVer = [regex]::Match((Get-Content $VersionFile -Raw), $verRe).Value

function Build($folder, $ver) {
  Push-Location $folder
  pyinstaller --noconfirm --clean --log-level WARN $Spec
  if ($LASTEXITCODE -ne 0) { throw "Build failed" }
  & $iscc /Q "/D$IssVar=$ver" $Iss
  if ($LASTEXITCODE -ne 0) { throw "Installer build failed" }
  Pop-Location
}
function Picture($name) {
  Add-Type -AssemblyName System.Windows.Forms, System.Drawing
  $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
  $bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
  $g = [System.Drawing.Graphics]::FromImage($bmp)
  $g.CopyFromScreen(0, 0, 0, 0, $bmp.Size)
  $ms = New-Object System.IO.MemoryStream
  $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
  $s = [Convert]::ToBase64String($ms.ToArray())
  "==PICTURE $name.png==" | Out-Host
  for ($i = 0; $i -lt $s.Length; $i += 3000) { "==B64 " + $s.Substring($i, [Math]::Min(3000, $s.Length - $i)) | Out-Host }
  "==END==" | Out-Host
}
function Running($exe) { @(Get-Process | Where-Object { $_.Path -eq $exe }) }

try { Set-DisplayResolution -Width 1920 -Height 1080 -Force } catch { }

# ---- the old copy, and what it will be offered
$old = Join-Path $env:RUNNER_TEMP "old"
robocopy $root $old /E /XD .git dist dist-installer build | Out-Null
$f = Join-Path $old $VersionFile
[IO.File]::WriteAllText($f, ([IO.File]::ReadAllText($f) -replace $verRe, "0.0.1"))
$server = $null
if (-not $Live) {
  Build $root $newVer
  $srv = Join-Path $env:RUNNER_TEMP "srv"
  New-Item -ItemType Directory $srv | Out-Null
  Copy-Item $SetupGlob $srv
  if ($ZipName) { Compress-Archive -Path "dist\$Dist" -DestinationPath "$srv\$ZipName" }
  $assets = @(Get-ChildItem $srv -File | ForEach-Object {
    @{ name = $_.Name; size = $_.Length; browser_download_url = "http://127.0.0.1:8765/$($_.Name)"
       digest = "sha256:" + (Get-FileHash $_.FullName).Hash.ToLower() } })
  @{ name = "$App $newVer - built today"; assets = $assets } | ConvertTo-Json -Depth 4 | Set-Content "$srv\release.json" -Encoding utf8NoBOM
  $server = Start-Process python -ArgumentList "-m", "http.server", "8765", "--bind", "127.0.0.1", "--directory", "`"$srv`"" -PassThru -WindowStyle Hidden
  $f = Join-Path $old $Updater
  $t = [IO.File]::ReadAllText($f) -replace '(?m)^API = .*$', 'API = "http://127.0.0.1:8765/release.json"' -replace '(?m)^DOWNLOADS = .*$', 'DOWNLOADS = "http://127.0.0.1:8765/"'
  if ($t -notmatch '127\.0\.0\.1:8765/release') { throw "Couldn't point the old copy at the stand-in" }
  [IO.File]::WriteAllText($f, $t)
}
Build $old "0.0.1"

function Try-Update($kind, $exe, $settingsPath) {
  "---- $kind copy: $exe" | Out-Host
  New-Item -ItemType Directory (Split-Path $settingsPath) -Force | Out-Null
  [IO.File]::WriteAllText($settingsPath, $SettingsText)
  $before = (Get-FileHash $exe).Hash
  # First just open it, to see the bar as a person would. Nothing may change until Update now is pressed.
  $p = Start-Process $exe -PassThru
  Start-Sleep 25
  Picture "$kind-offer"
  if ((Get-FileHash $exe).Hash -ne $before) { throw "It updated without being asked" }
  Running $exe | Stop-Process -Force
  Start-Sleep 3
  # Now press Update now.
  $p = Start-Process $exe -ArgumentList "--press-update" -PassThru
  $ok = $false
  for ($i = 0; $i -lt 240; $i++) {
    Start-Sleep 2
    $now = Running $exe
    if ($now.Count -and ($now.Id -notcontains $p.Id) -and (Get-FileHash $exe).Hash -ne $before) { $ok = $true; break }
  }
  Start-Sleep 20
  Picture "$kind-after"
  if (-not $ok) { throw "$kind copy didn't update and reopen" }
  if (-not (Running $exe).Count) { throw "$kind copy didn't stay open after the update" }
  if (-not (Select-String -Path $settingsPath -SimpleMatch $Keep -Quiet)) { throw "$kind copy lost its settings" }
  Running $exe | Stop-Process -Force
  Start-Sleep 3
  $left = @(Get-ChildItem $env:TEMP -Directory -Filter "*-update-*")
  "$kind copy: updated after $($i * 2 + 2)s, reopened, settings kept, temp folders left: $($left.Count)" | Out-Host
}

# ---- the installed copy
$dir = "$env:LOCALAPPDATA\Programs\$App"
$setup = (Get-ChildItem (Join-Path $old $SetupGlob))[0].FullName
$p = Start-Process $setup -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", "/DIR=`"$dir`"" -PassThru -Wait
if ($p.ExitCode -ne 0) { throw "Installing the old copy failed" }
$reg = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*"
$shown = { (Get-ItemProperty $reg | Where-Object { $_.DisplayName -eq $App -or $_.DisplayName -like "$App *.*" }).DisplayVersion }
"Installed the old copy, Windows shows version $(& $shown)"
Try-Update "installed" "$dir\$App.exe" $ExecutionContext.InvokeCommand.ExpandString($Settings)
$v = & $shown
if ($v -ne $newVer) { throw "Windows shows version $v, not $newVer" }
"INSTALLED COPY OK: 0.0.1 -> $v"

# ---- the unzipped copy
if ($ZipName) {
  $port = Join-Path $env:RUNNER_TEMP "unzipped"
  Copy-Item (Join-Path $old "dist\$Dist") $port -Recurse
  Get-ChildItem $port -Filter "unins*" | Remove-Item
  Set-Content "$port\my notes.txt" "mine"
  Try-Update "unzipped" "$port\$App.exe" $ExecutionContext.InvokeCommand.ExpandString($PortableSettings)
  if (-not (Test-Path "$port\my notes.txt")) { throw "It removed a file that isn't its own" }
  "UNZIPPED COPY OK"
}
if ($server) { Stop-Process -Id $server.Id -Force }
exit 0
