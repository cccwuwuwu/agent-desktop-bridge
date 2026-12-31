# Install agent-desktop-bridge helpers locally.
$dst = "$env:USERPROFILE\.agent-desktop-bridge"
New-Item -ItemType Directory -Force $dst | Out-Null
Copy-Item "$PSScriptRoot\bin\*" $dst -Force
Copy-Item "$PSScriptRoot\..\skill\windows-desktop-SKILL.md" "$dst\SKILL.md" -Force -ErrorAction SilentlyContinue
Write-Host "Installed to $dst"
Write-Host "Codex: node $dst\app_call.mjs <tool> <args.json> <sourceThreadId>"
Write-Host "WorkBuddy: python $dst\wb_dispatch.py new|send|status|wait|read|list|doctor"
Write-Host "Approve: python $dst\approve.py (needs Codex Usage Monitor CDP 9335)"

python -c "import websockets" 2>$null; if ($LASTEXITCODE -ne 0) { Write-Host "websockets missing: pip install websockets (needed for approve.py)" } else { Write-Host "websockets ok" }
