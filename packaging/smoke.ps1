# Starts ifs-dev-mcp.exe as an MCP client would (stdin/stdout) and checks that it answers:
# initialize, the tool and prompt lists, one rendered prompt (so the bundled prompt files
# are found) and the status tool. Needs only Windows PowerShell, no Python.
#   powershell -File packaging\smoke.ps1 -Exe dist\ifs-dev-mcp.exe
param([Parameter(Mandatory = $true)][string]$Exe, [int]$TimeoutSeconds = 120)
$ErrorActionPreference = "Stop"

function Say($text) { [Console]::Out.WriteLine($text); [Console]::Out.Flush() }

$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = (Resolve-Path $Exe).Path
$psi.UseShellExecute = $false
$psi.CreateNoWindow = $true
$psi.RedirectStandardInput = $true
$psi.RedirectStandardOutput = $true
$psi.RedirectStandardError = $true
$psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
$p = [System.Diagnostics.Process]::Start($psi)
$stderr = $p.StandardError.ReadToEndAsync()

# Raw UTF-8 bytes: Windows PowerShell's StandardInput writer can start with a byte order mark,
# which the server can't parse.
$utf8 = New-Object System.Text.UTF8Encoding($false)
function Send($msg) {
    $bytes = $utf8.GetBytes(($msg | ConvertTo-Json -Depth 10 -Compress) + "`n")
    $p.StandardInput.BaseStream.Write($bytes, 0, $bytes.Length)
    $p.StandardInput.BaseStream.Flush()
}

# Stops the server and fails with what it wrote to stderr. The onefile exe is a launcher
# plus a Python child that holds the pipes, so the whole process tree is killed.
function Fail($why) {
    & taskkill.exe /T /F /PID $p.Id 2>&1 | Out-Null
    [void]$p.WaitForExit(10000)
    $err = if ($stderr.Wait(10000)) { $stderr.Result } else { "(stderr still open)" }
    Say "FAILED: $why"
    Say "server stderr:"
    Say $err
    exit 1
}

function Receive($id) {
    while ($true) {
        $read = $p.StandardOutput.ReadLineAsync()
        if (-not $read.Wait($TimeoutSeconds * 1000)) { Fail "no answer to request $id within $TimeoutSeconds s" }
        $line = $read.Result
        if ($null -eq $line) { Fail "the server closed its output" }
        $m = $line | ConvertFrom-Json
        if ($m.id -eq $id) {
            if ($m.error) { throw "request $id failed: $($m.error.message)" }
            return $m.result
        }
    }
}

Say "started $($psi.FileName) (pid $($p.Id))"
Send @{ jsonrpc = "2.0"; id = 1; method = "initialize"; params = @{
        protocolVersion = "2025-06-18"; capabilities = @{}; clientInfo = @{ name = "smoke"; version = "0" } } }
$init = Receive 1
Say "server: $($init.serverInfo.name) $($init.serverInfo.version)"
Send @{ jsonrpc = "2.0"; method = "notifications/initialized" }

Send @{ jsonrpc = "2.0"; id = 2; method = "tools/list" }
$tools = (Receive 2).tools
Say "tools: $($tools.Count)"
if ($tools.Count -lt 10) { throw "expected the server's tools, got $($tools.Count)" }

Send @{ jsonrpc = "2.0"; id = 3; method = "prompts/list" }
$prompts = (Receive 3).prompts
Say "prompts: $(($prompts | ForEach-Object { $_.name }) -join ', ')"
if ($prompts.Count -lt 1) { throw "no prompts: the prompt files weren't bundled" }

Send @{ jsonrpc = "2.0"; id = 4; method = "prompts/get"; params = @{
        name = "extend-enumeration"; arguments = @{ enumeration = "ExampleType"; values = "Extra" } } }
$text = (Receive 4).messages[0].content.text
if (-not $text -or $text.Length -lt 200) { throw "the extend-enumeration prompt didn't render" }
Say "prompt: $($text.Length) characters"

Send @{ jsonrpc = "2.0"; id = 5; method = "tools/call"; params = @{ name = "status"; arguments = @{} } }
$status = (Receive 5).content[0].text
if ($status -notmatch "^ifs-dev-mcp ") { throw "unexpected status: $status" }
Say "status:"
$status -split "`n" | Select-Object -First 3 | ForEach-Object { Say "  $_" }

$p.StandardInput.BaseStream.Close()
if (-not $p.WaitForExit(60000)) { Fail "the server didn't exit after stdin closed" }
Say "exit: $($p.ExitCode)"
if ($p.ExitCode -ne 0) { throw "the server exited with $($p.ExitCode): $($stderr.Result)" }
Say "OK"
