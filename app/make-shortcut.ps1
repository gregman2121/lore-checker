# Creates "Lore Checker.lnk" on the desktop. It starts the app with pythonw (no console window) and opens the page.
$repo = Split-Path -Parent $PSScriptRoot
$python = (& py -c "import sys; print(sys.executable)").Trim()
$pythonw = Join-Path (Split-Path -Parent $python) "pythonw.exe"
if (-not (Test-Path $pythonw)) { throw "pythonw.exe not found next to $python" }
$link = Join-Path ([Environment]::GetFolderPath("Desktop")) "Lore Checker.lnk"
$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($link)
$s.TargetPath = $pythonw
$s.Arguments = '"' + (Join-Path $repo "app\lorecheck_app.py") + '"'
$s.WorkingDirectory = $repo
$s.Description = "Check lore scripts against the game's wiki"
$s.Save()
"Created $link"
