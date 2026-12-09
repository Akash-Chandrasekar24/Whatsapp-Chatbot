# One command for all servers.
#   .\servers.ps1 up       start backend, MCP server, LiteLLM proxy and ngrok (each in its own window; skips what already runs)
#   .\servers.ps1 down     stop all of them
#   .\servers.ps1 status   show what is running and the public ngrok URL
param([ValidateSet("up", "down", "status")][string]$Action = "status")

$root = $PSScriptRoot
$services = @(
    @{ Name = "MCP server";     Port = 8080; Dir = "whatsapp_chatbot_mcp";     Cmd = "uv run python main.py" },
    @{ Name = "LiteLLM proxy";  Port = 4000; Dir = "whatsapp_chatbot_backend\litellm"; Cmd = "cmd /c .\start_litellm.bat" },
    @{ Name = "Backend";        Port = 8000; Dir = "whatsapp_chatbot_backend"; Cmd = "uv run uvicorn app.main:app --port 8000" },
    @{ Name = "ngrok";          Port = 4040; Dir = "";                         Cmd = "ngrok http 8000" }
)

function Test-Port($port) { [bool](Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) }

switch ($Action) {
    "up" {
        foreach ($s in $services) {
            if (Test-Port $s.Port) { Write-Host "$($s.Name): already running"; continue }
            $dir = Join-Path $root $s.Dir
            $title = $s.Name
            $command = "`$Host.UI.RawUI.WindowTitle = '$title'; Set-Location '$dir'; $($s.Cmd)"
            Start-Process powershell -ArgumentList "-NoExit", "-Command", $command
            Write-Host "$($s.Name): starting"
        }
        Write-Host "`nLiteLLM takes about 3 minutes. Check with: .\servers.ps1 status"
    }
    "down" {
        foreach ($s in $services) {
            Get-NetTCPConnection -LocalPort $s.Port -State Listen -ErrorAction SilentlyContinue |
                ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
        }
        Get-Process ngrok -ErrorAction SilentlyContinue | Stop-Process -Force
        Write-Host "All servers stopped (close their windows if any are left open)."
    }
    "status" {
        foreach ($s in $services) { "{0,-14} port {1,-5} {2}" -f $s.Name, $s.Port, $(if (Test-Port $s.Port) { "UP" } else { "down" }) }
        try { "`nPublic URL: " + (Invoke-RestMethod http://localhost:4040/api/tunnels).tunnels[0].public_url } catch { "`nNo ngrok tunnel" }
    }
}
