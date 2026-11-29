"""Offline staging only: preserve source and derive window-close wiring."""
import argparse
import ast
from pathlib import Path

BASE = "research/no12-prebuy-causal-runtime-20261011/"
MORNING = "research/no11-morning-master-20261103/"
UI = MORNING + "Start-No11OneClick.ps1"
STANDBY = MORNING + "Start-No11PreopenStandby.ps1"
OPERATOR = BASE + "windows/Run-No11ReceivedSessionOperatorLive.ps1"
CONTROLLER = BASE + "tools/no11_received_session_controller.py"
NATIVE = BASE + "windows/Start-No11UnifiedLauncher.ps1"

PS_LATCH = r"""$arkCloseDay=[DateTimeOffset]::UtcNow.ToOffset([TimeSpan]::FromHours(9)).ToString('yyyy-MM-dd')
$arkCloseLatch=Join-Path (Join-Path $env:LOCALAPPDATA 'ArkTerminal\No12\unified-launcher') ('WINDOW-CLOSE-'+$arkCloseDay+'.stop')
"""
UI_CLOSE = r"""$form.Add_FormClosing({
 param($sender,$eventArgs)
 try{
  $closeDay=[DateTimeOffset]::UtcNow.ToOffset([TimeSpan]::FromHours(9)).ToString('yyyy-MM-dd')
  $queued=Join-Path $store ('PREOPEN-'+$closeDay+'.request.json')
  $started=Join-Path $store ('TRADE-'+$closeDay+'.launch.json')
  if($script:closeTradeRequested -or (Test-Path -LiteralPath $queued) -or (Test-Path -LiteralPath $started)){
   $answer=[System.Windows.Forms.MessageBox]::Show(
    (-join [char[]]@(0x41,0x52,0x4b,0x3092,0x505c,0x6b62,0x3057,0x307e,0x3059,0x304b,0xff1f,0x20,0x767a,0x6ce8,0x6e08,0x307f,0x306e,0x6ce8,0x6587,0x30fb,0x4fdd,0x6709,0x682a,0x306f,0x81ea,0x52d5,0x3067,0x53d6,0x308a,0x6d88,0x3057,0x30fb,0x58f2,0x5374,0x3057,0x307e,0x305b,0x3093,0x3002)),
    'ARK - STOP REQUEST',[System.Windows.Forms.MessageBoxButtons]::YesNo,[System.Windows.Forms.MessageBoxIcon]::Warning)
   if($answer -ne [System.Windows.Forms.DialogResult]::Yes){$eventArgs.Cancel=$true;return}
   $stopPath=Join-Path $store ('WINDOW-CLOSE-'+$closeDay+'.stop')
   try{
    $f=[IO.File]::Open($stopPath,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
    try{$data=[Text.Encoding]::ASCII.GetBytes('STOP'+[char]10);$f.Write($data,0,$data.Length);$f.Flush($true)}finally{$f.Dispose()}
   }catch [IO.IOException]{if(-not (Test-Path -LiteralPath $stopPath -PathType Leaf)){throw}}
  }
 }catch{
  $eventArgs.Cancel=$true
  [void][System.Windows.Forms.MessageBox]::Show('STOP REQUEST NOT CONFIRMED. Check engine and broker manually.')
 }
})
"""
STANDBY_CHECK = " if(Test-Path -LiteralPath $arkCloseLatch){Write-Host 'NO11_PREOPEN_STANDBY=STOP_REQUESTED_NO_RETRY';exit 0}\n"
OPERATOR_WRAPPER = r"""
# Visible console is a stop owner. The original operator runs in a detached
# child retaining the original PowerShell finally and controller cleanup.
if(-not $PreflightOnly -and $env:ARK_NO11_DETACHED_OPERATOR -cne '1'){
 Need $IApproveFullArkLiveOrdersForThisSession.IsPresent 'SAME_DAY_OPERATOR_APPROVAL_REQUIRED'
 $python=if($PythonExecutable){Private $PythonExecutable}else{Private (Join-Path $root 'frozen-p1-replay\runtime-py312-sklearn180\Scripts\python.exe')}
 $supervisor=Join-Path $engine 'tools\no11_window_close_supervisor.py'
 Need (Test-Path -LiteralPath $supervisor -PathType Leaf) 'CLOSE_SUPERVISOR_MISSING'
 $svArgs=@('-B',(Quote $supervisor),'--owner',[string]$PID,'--script',(Quote $PSCommandPath),
  '--config',(Quote (Private $ConfigFile)),'--account',(Quote (Private $AccountWorkbookPath)),
  '--order-ids',(Quote (Private $OrderIdWorkbookPath)),'--python',(Quote $python),'--operator-approved')
 if($ResumeRun){$svArgs+=@('--resume',(Quote (Private $ResumeRun $true)))}
 $sv=Start-Process -FilePath $python -ArgumentList ($svArgs -join ' ') -PassThru -WindowStyle Hidden
 $sv.WaitForExit()
 exit $sv.ExitCode
}
"""
STOP_DISPLAY = r"""  # Read-only stop evidence cannot authorize a resume.
  $closeInfo=Join-Path $PSScriptRoot 'no11_window_close_display.py'
  Need (Test-Path -LiteralPath $closeInfo -PathType Leaf) 'WINDOW_CLOSE_DISPLAY_MISSING'
  $closeLines=@(& $python -B -X utf8 $closeInfo --store $store)
  if($LASTEXITCODE -ne 0 -or $closeLines.Count -ne 1){throw 'WINDOW_CLOSE_STATUS_UNVERIFIED'}
  $closeState=$closeLines[0]
  if($closeState -ne 'NONE'){
   $status.Text=$closeState+[Environment]::NewLine+$status.Text
   $trade.Enabled=$false
   if(Get-Variable disabledTradeOverlay -ErrorAction SilentlyContinue){
    $disabledTradeOverlay.Text=$closeState
   }
  }
"""
STANDBY_ACK = r""" if(Test-Path -LiteralPath $arkCloseLatch){
  if((-not (Test-Path -LiteralPath $claim)) -and (-not (Test-Path -LiteralPath $tradeMarker))){
   $ack=Join-Path $store ('WINDOW-CLOSE-'+$arkCloseDay+'.standby-stopped')
   if(-not (Test-Path -LiteralPath $ack)){
    $f=[IO.File]::Open($ack,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
    try{$data=[Text.Encoding]::ASCII.GetBytes('STOPPED_BEFORE_CLAIM'+[char]10);$f.Write($data,0,$data.Length);$f.Flush($true)}finally{$f.Dispose()}
   }
  }
  Write-Host 'NO11_PREOPEN_STANDBY=STOP_REQUESTED_NO_RETRY'
  exit 0
 }
"""
EDITS = {
 UI: (
  ("  $review.Enabled=($s.PSObject.Properties.Name -contains 'runHealth' -and $s.runHealth.state -ne 'NO_RUN_POINTER')\n", "  $review.Enabled=($s.PSObject.Properties.Name -contains 'runHealth' -and $s.runHealth.state -ne 'NO_RUN_POINTER')\n" + STOP_DISPLAY),
  ("$trade.Add_Click({", "$script:closeTradeRequested=$false\n$trade.Add_Click({\n" + PS_LATCH + " if(Test-Path -LiteralPath $arkCloseLatch){RefreshUi;return}"),
  ("  $id=StartOriginal 'Trade'", "  $script:closeTradeRequested=$true\n  $id=StartOriginal 'Trade'"),
  ("$form.Add_FormClosed({$timer.Stop()})", UI_CLOSE + "$form.Add_FormClosed({$timer.Stop()})"),
 ),
 STANDBY: (
  ("$now=Clock\n", PS_LATCH + "$now=Clock\n"),
  (" if($Mode -eq 'Arm'){\n", " if($Mode -eq 'Arm'){\n  Need (-not (Test-Path -LiteralPath $arkCloseLatch)) 'WINDOW_CLOSE_STOP_LATCHED'\n"),
  ("  Start-Sleep -Milliseconds 500\n", STANDBY_ACK + "  Start-Sleep -Milliseconds 500\n"),
  (" $launchClock=Clock\n", STANDBY_ACK + " $launchClock=Clock\n"),
  (" $native=Start-Process -FilePath", STANDBY_CHECK + " $native=Start-Process -FilePath"),
 ),
 NATIVE: (
  (" $process=Start-Process -FilePath 'powershell.exe' -ArgumentList ($cmd -join ' ') -WorkingDirectory $PSScriptRoot -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru", " $window=@{}\n if($kind -ceq 'TRADE'){$window.WindowStyle='Hidden'}\n $process=Start-Process -FilePath 'powershell.exe' -ArgumentList ($cmd -join ' ') -WorkingDirectory $PSScriptRoot -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru @window"),
 ),
 OPERATOR: (
  ("$child=$null;$stop='';$exitCode=2", OPERATOR_WRAPPER + PS_LATCH + "$child=$null;$stop='';$exitCode=2"),
  (" }else{\n  $id=[guid]::NewGuid()", " }else{\n  Need (-not (Test-Path -LiteralPath $arkCloseLatch)) 'WINDOW_CLOSE_STOP_LATCHED'\n  $id=[guid]::NewGuid()"),
 ),
 CONTROLLER: (
  ("import argparse\n", "import argparse\nfrom no11_window_close_supervisor import stop_requested, WindowCloseRequested\n"),
  ("    history = recovery.history(run_root)\n", "    if allow_explicit_live and stop_requested(config['sessionDate']):\n        return\n    history = recovery.history(run_root)\n"),
  ("            while not attempt.ready.exists():\n", "            while not attempt.ready.exists():\n                if allow_explicit_live and stop_requested(config['sessionDate']):\n                    raise WindowCloseRequested\n"),
  ("            def stopped():\n", "            def stopped():\n                if allow_explicit_live and stop_requested(config['sessionDate']):\n                    raise WindowCloseRequested\n"),
  ("            if resume_run is None:\n                recovery.register", "            if allow_explicit_live and stop_requested(config['sessionDate']):\n                return run_root\n            if resume_run is None:\n                recovery.register"),
  ("            launch_same_run(config, prepared, run_root, recovery, bootstrap,\n                            allow_explicit_live=allow_explicit_live,\n                            popen=popen, sleep=sleep)", "            try:\n                launch_same_run(config, prepared, run_root, recovery, bootstrap,\n                                allow_explicit_live=allow_explicit_live,\n                                popen=popen, sleep=sleep)\n            except WindowCloseRequested:\n                # Only reached if the original collector/consumer cleanup did not fail.\n                print('NO11_WINDOW_CLOSE=CONTROLLER_CLEANUP_RETURNED', flush=True)"),
 ),
}

def transform(path, raw):
    bom = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
    text = raw.decode("utf-8-sig")
    crlf = "\r\n" in text
    src = text.replace("\r\n", "\n")
    if "ARK_WINDOW_CLOSE_STAGE_V2" in src or "\r" in src:
        raise ValueError("UNKNOWN_LINE_ENDINGS")
    out = src
    for old, new in EDITS[path]:
        if out.count(old) != 1:
            raise ValueError("UNKNOWN_SOURCE_SPAN: " + path + ": " + old)
        out = out.replace(old, new, 1)
    inverse = out
    for old, new in reversed(EDITS[path]):
        if inverse.count(new) != 1:
            raise ValueError("NONREVERSIBLE")
        inverse = inverse.replace(new, old, 1)
    if inverse != src:
        raise ValueError("NONREVERSIBLE")
    if path.endswith(".py"):
        ast.parse(out)
    out = ("# ARK_WINDOW_CLOSE_STAGE_V2\n" + out) if not out.startswith("#!") else out.replace("\n", "\n# ARK_WINDOW_CLOSE_STAGE_V2\n", 1)
    return bom + (out.replace("\n", "\r\n") if crlf else out).encode()

def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--staging-checkout", type=Path, required=True)
    a = cli.parse_args()
    root = a.staging_checkout.resolve()
    if not (root / ".git").exists():
        raise ValueError("GIT_CHECKOUT_REQUIRED")
    changes = {path: transform(path, (root / path).read_bytes()) for path in EDITS}
    for path, data in changes.items():
        (root / path).write_bytes(data)
    print("WINDOW_CLOSE_STAGE_ONLY=True\nORDER_TRANSMISSION=False\nPC_INSTALLED=False")

if __name__ == "__main__":
    main()
