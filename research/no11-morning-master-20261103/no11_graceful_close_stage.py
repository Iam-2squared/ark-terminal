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
REARM = MORNING + "no11_same_session_rearm.py"
RESUME = MORNING + "Resume-No11SameSession.ps1"

PS_LATCH = r"""$arkCloseDay=[DateTimeOffset]::UtcNow.ToOffset([TimeSpan]::FromHours(9)).ToString('yyyy-MM-dd')
$arkCloseLatch=Join-Path (Join-Path $env:LOCALAPPDATA 'ArkTerminal\No12\unified-launcher') ('WINDOW-CLOSE-'+$arkCloseDay+'.stop')
"""
UI_CLOSE = r"""$form.Add_FormClosing({
 param($sender,$eventArgs)
 try{
  $closeDay=[DateTimeOffset]::UtcNow.ToOffset([TimeSpan]::FromHours(9)).ToString('yyyy-MM-dd')
  $queued=Join-Path $store ('PREOPEN-'+$closeDay+'.request.json')
  $claimed=Join-Path $store ('PREOPEN-'+$closeDay+'.execution-claimed')
  $closeClock=[DateTimeOffset]::UtcNow.ToOffset([TimeSpan]::FromHours(9)).ToString('HH:mm:ss')
  $pending=($closeClock -ge '06:00:00' -and $closeClock -lt '09:02:00' -and
    (Test-Path -LiteralPath $queued -PathType Leaf) -and -not (Test-Path -LiteralPath $claimed))
  # Historical reservation/launch files alone do not establish a running engine.
  $processes=@(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object {
    $_.ProcessId -ne $PID -and $_.Name -match '^(powershell|pwsh|python|pythonw)([.]exe)?
   $answer=[System.Windows.Forms.MessageBox]::Show(
    (-join [char[]]@(0x41,0x52,0x4b,0x3092,0x505c,0x6b62,0x3057,0x307e,0x3059,0x304b,0xff1f,0x20,0x767a,0x6ce8,0x6e08,0x307f,0x306e,0x6ce8,0x6587,0x30fb,0x4fdd,0x6709,0x682a,0x306f,0x81ea,0x52d5,0x3067,0x53d6,0x308a,0x6d88,0x3057,0x30fb,0x58f2,0x5374,0x3057,0x307e,0x305b,0x3093,0x3002)),
    'ARK - STOP REQUEST',[System.Windows.Forms.MessageBoxButtons]::YesNo,[System.Windows.Forms.MessageBoxIcon]::Warning,[System.Windows.Forms.MessageBoxDefaultButton]::Button2)
   if($answer -ne [System.Windows.Forms.DialogResult]::Yes){$eventArgs.Cancel=$true;return}
   $suffix=if($script:closeResumeRequested -or (Test-Path -LiteralPath (Join-Path $store ('WINDOW-CLOSE-'+$closeDay+'.resume.json')))){'.resume.stop'}else{'.stop'}
   $stopPath=Join-Path $store ('WINDOW-CLOSE-'+$closeDay+$suffix)
   try{
    $f=[IO.File]::Open($stopPath,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
    try{$data=[Text.Encoding]::ASCII.GetBytes('STOP'+[char]10);$f.Write($data,0,$data.Length);$f.Flush($true)}finally{$f.Dispose()}
   }catch [IO.IOException]{if(-not (Test-Path -LiteralPath $stopPath -PathType Leaf)){throw}}
  }else{
   # Preserve the already accepted idle OneClick confirmation. No latch is written.
   $answer=[System.Windows.Forms.MessageBox]::Show(
    'Close ARK OneClick?','ARK - CLOSE',
    [System.Windows.Forms.MessageBoxButtons]::YesNo,[System.Windows.Forms.MessageBoxIcon]::Question,
    [System.Windows.Forms.MessageBoxDefaultButton]::Button2)
   if($answer -ne [System.Windows.Forms.DialogResult]::Yes){$eventArgs.Cancel=$true;return}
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
   if($closeState -in @('STOPPED / RESUME CHECK REQUIRED','RESUME AVAILABLE')){
    $review.Text=if($closeState -ceq 'RESUME AVAILABLE'){'RESUME / SAME SESSION'}else{'CHECK RESUME / SAME SESSION'}
    $review.Enabled=$true
   }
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
REARM_EDITS = (
 ("          run_root, manual_confirmed=False, at=None, apply=False):",
  "          run_root, manual_confirmed=False, at=None, apply=False, voluntary_stop=False):"),
 ("        need(closed_collector_proven(last), \"RECOVERY_REQUIRES_CLOSED_COLLECTOR\")",
  "        need(closed_collector_proven(last), \"RECOVERY_REQUIRES_CLOSED_COLLECTOR\")\n        stop_sha = None\n        if voluntary_stop:\n            from no11_window_resume_gate import verified_stop\n            stop_sha = verified_stop(store, day, run, last)\n            if apply:\n                from no11_window_resume_gate import eligible\n                reviewed, _ = eligible(store, day, at)\n                need(reviewed['runRoot'] == str(run) and reviewed['attempt'] == attempts[-1].name, 'VOLUNTARY_REVIEW_CHANGED')"),
 ("            need(type(reasons) is list and bool(reasons) and\n                 set(reasons) <= SAFE_SOURCE_HALTS, \"NOT_SOURCE_ONLY_HALT\")",
  "            healthy_stop = voluntary_stop and reasons in (None, [])\n            need(healthy_stop or (type(reasons) is list and bool(reasons) and\n                 set(reasons) <= SAFE_SOURCE_HALTS), \"NOT_SOURCE_ONLY_HALT\")\n            if healthy_stop:\n                result.update(status='CLEAN_STOP_NATIVE_RESUME_READY' if apply else 'READ_ONLY_ELIGIBLE',\n                              matchedOrders=evaluation['matchedOrders'], matchedArkPositions=evaluation['matchedArkPositions'],\n                              resumeRun=str(run), collectorAttempt=attempts[-1].name,\n                              voluntaryStopSha256=stop_sha, observationSha256=observation_sha,\n                              entryHaltPreserved=True, exitOnlyContinuation=exit_only)\n                return result"),
 ("                          exitOnlyContinuation=exit_only)\n            if not apply:",
  "                          exitOnlyContinuation=exit_only)\n            if voluntary_stop:\n                result.update(collectorAttempt=attempts[-1].name, voluntaryStopSha256=stop_sha, observationSha256=observation_sha)\n            if not apply:"),
 ("    p.add_argument(\"--apply\", action=\"store_true\")",
  "    p.add_argument(\"--apply\", action=\"store_true\")\n    p.add_argument(\"--voluntary-stop\", action=\"store_true\")"),
 ("                       run_root=a.run, manual_confirmed=a.manual_confirmed, apply=a.apply)",
  "                       run_root=a.run, manual_confirmed=a.manual_confirmed, apply=a.apply, voluntary_stop=a.voluntary_stop)\n        if a.voluntary_stop and not a.apply and result.get('status') == 'READ_ONLY_ELIGIBLE':\n            from no11_window_resume_gate import preview_receipt, prefix\n            import uuid\n            at = now_jst()\n            receipt = preview_receipt(a.launcher_store, at.date().isoformat(), stop_sha=result['voluntaryStopSha256'],\n                run=result['resumeRun'], attempt=result['collectorAttempt'], observation_sha=result['observationSha256'], at=at)\n            f = prefix(a.launcher_store, at.date().isoformat())\n            with f.with_name(f.name + '-' + uuid.uuid4().hex + '.review.json').open('x', encoding='utf-8') as out:\n                json.dump(receipt, out, separators=(',', ':'))\n                out.write('\\n')"),
)

RESUME_EDITS = (
 (" [switch]$Apply,", " [switch]$Apply,\n [switch]$WindowCloseResume,\n [switch]$PreviewWindowClose,"),
 ("Need $Apply.IsPresent 'APPLY_EXPLICITLY_REQUIRED'", "Need ($Apply.IsPresent -or $PreviewWindowClose.IsPresent) 'APPLY_EXPLICITLY_REQUIRED'\nNeed (-not $PreviewWindowClose -or ($WindowCloseResume -and -not $Apply)) 'PREVIEW_FLAGS'"),
 ("[string]$_.CommandLine -match 'Run-No11ReceivedSessionOperatorLive|no11_received_session_controller|Probe-No11Chart50ContinuousReadOnly|Invoke-No11MsiiOrder'",
  "[string]$_.CommandLine -match 'Run-No11ReceivedSessionOperatorLive|no11_received_session_controller|Probe-No11Chart50ContinuousReadOnly|Invoke-No11MsiiOrder|no11_window_close_supervisor|Observe-No11AccountReadOnly'"),
 ("if($attempt.status -ceq 'CONNECTED'){", "if($WindowCloseResume){Need ($attempt.status -ceq 'CLOSED' -and $attempt.exitCode -eq 0) 'VOLUNTARY_STOP_NOT_CLOSED'}\nif($attempt.status -ceq 'CONNECTED'){"),
 ("$applyResult=@(& $python -B -X utf8 $rearmTool @arguments --apply)",
  "if($WindowCloseResume){$arguments+=@('--voluntary-stop')}\nif($PreviewWindowClose){\n $preview=@(& $python -B -X utf8 $rearmTool @arguments)\n Need ($LASTEXITCODE -eq 0 -and $preview.Count -eq 1) 'PREVIEW_NOT_ELIGIBLE'\n $checked=$preview[0]|ConvertFrom-Json\n Need ($checked.status -ceq 'READ_ONLY_ELIGIBLE' -and $checked.orderTransmission -eq $false) 'PREVIEW_NOT_ELIGIBLE'\n Write-Host 'NO11_WINDOW_RESUME=REVIEWED_AVAILABLE_NO_TRADE'\n return\n}\n$applyResult=@(& $python -B -X utf8 $rearmTool @arguments --apply)"),
 ("      $applied.status -in @('SOURCE_HALT_REARMED_FOR_NATIVE_RESUME','EXIT_ONLY_NATIVE_RESUME_READY')",
  "      $applied.status -in @('SOURCE_HALT_REARMED_FOR_NATIVE_RESUME','EXIT_ONLY_NATIVE_RESUME_READY','CLEAN_STOP_NATIVE_RESUME_READY')"),
 ("        $applied.entryHaltClearedAfterReconciliation -eq $true))) 'REARM_RESULT_INVALID'",
  "        $applied.entryHaltClearedAfterReconciliation -eq $true) -or\n       ($WindowCloseResume -and $applied.status -ceq 'CLEAN_STOP_NATIVE_RESUME_READY' -and $applied.entryHaltPreserved -eq $true))) 'REARM_RESULT_INVALID'"),
 ("$process=Start-Process -FilePath 'powershell.exe' -ArgumentList ($arguments -join ' ') -WorkingDirectory (Split-Path $native -Parent) -RedirectStandardOutput $log -RedirectStandardError $err -WindowStyle Hidden -PassThru",
  "$previousToken=[Environment]::GetEnvironmentVariable('ARK_NO11_WINDOW_RESUME_TOKEN','Process')\ntry{\n if($WindowCloseResume){\n  $permit=Join-Path $store ('WINDOW-CLOSE-'+$day+'.resume.json')\n  Need (-not (Test-Path -LiteralPath (Join-Path $store ('WINDOW-CLOSE-'+$day+'.resume.stop')))) 'RESUME_STOP_REQUESTED'\n  $proof=[ordered]@{schemaId='ARK_WINDOW_CLOSE_RESUME_PERMIT_V1';sessionDate=$day;token=$id;runRoot=$run;attempt=$attempts[-1].Name;originalStopSha256=$applied.voluntaryStopSha256;orderResendAllowed=$false}\n  $f=[IO.File]::Open($permit,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)\n  try{$raw=[Text.UTF8Encoding]::new($false).GetBytes(($proof|ConvertTo-Json -Compress)+[char]10);$f.Write($raw,0,$raw.Length);$f.Flush($true)}finally{$f.Dispose()}\n  [Environment]::SetEnvironmentVariable('ARK_NO11_WINDOW_RESUME_TOKEN',$id,'Process')\n }\n $process=Start-Process -FilePath 'powershell.exe' -ArgumentList ($arguments -join ' ') -WorkingDirectory (Split-Path $native -Parent) -RedirectStandardOutput $log -RedirectStandardError $err -WindowStyle Hidden -PassThru\n}finally{[Environment]::SetEnvironmentVariable('ARK_NO11_WINDOW_RESUME_TOKEN',$previousToken,'Process')}"),
)

REVIEW_RESUME = r"""
  $closeInfo=Join-Path $PSScriptRoot 'no11_window_close_display.py'
  Need (Test-Path -LiteralPath $closeInfo -PathType Leaf) 'WINDOW_CLOSE_DISPLAY_MISSING'
  $closeState=@(& $python -B -X utf8 $closeInfo --store $store)
  Need ($LASTEXITCODE -eq 0 -and $closeState.Count -eq 1) 'WINDOW_CLOSE_STATUS_UNVERIFIED'
  if($closeState[0] -in @('STOPPED / RESUME CHECK REQUIRED','RESUME AVAILABLE')){
   $resumeNow=($closeState[0] -ceq 'RESUME AVAILABLE')
   $tool=Join-Path $PSScriptRoot 'Resume-No11SameSession.ps1'
   Need (Test-Path -LiteralPath $tool -PathType Leaf) 'RESUME_COMPONENT_MISSING'
   $prompt=if($resumeNow){'Resume the SAME session now? Confirm current broker orders, executions and holdings. Existing orders are never resent.'}else{'Check whether SAME-session resume is available? Confirm current orders, executions and holdings in Market Speed II. This check does not start Trade.'}
   $answer=[System.Windows.Forms.MessageBox]::Show($prompt,'ARK - SAME SESSION',[System.Windows.Forms.MessageBoxButtons]::YesNo,[System.Windows.Forms.MessageBoxIcon]::Warning)
   if($answer -ne [System.Windows.Forms.DialogResult]::Yes){return}
   if($resumeNow){$script:closeResumeRequested=$true}
   $review.Enabled=$false
   $args=@('-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',(Quote $tool),'-WindowCloseResume','-IConfirmSameDayBrokerOrdersAndPositions')
   if($resumeNow){$args+=@('-Apply')}else{$args+=@('-PreviewWindowClose')}
   $out=LogFiles 'VoluntaryResume'
   [void](Start-Process -FilePath 'powershell.exe' -ArgumentList ($args -join ' ') -WorkingDirectory $PSScriptRoot -RedirectStandardOutput $out[0] -RedirectStandardError $out[1] -WindowStyle Hidden -PassThru)
   $status.Text=if($resumeNow){'RESUME REQUESTED - check logs'}else{'RESUME REVIEW REQUESTED - no Trade'}
   return
  }
  if($closeState[0] -ne 'NONE'){RefreshUi;return}
"""

EDITS = {
 REARM: REARM_EDITS,
 RESUME: RESUME_EDITS,
 UI: (
  ("  $review.Enabled=($s.PSObject.Properties.Name -contains 'runHealth' -and $s.runHealth.state -ne 'NO_RUN_POINTER')\n", "  $review.Enabled=($s.PSObject.Properties.Name -contains 'runHealth' -and $s.runHealth.state -ne 'NO_RUN_POINTER')\n" + STOP_DISPLAY),
  ("$trade.Add_Click({", "$script:closeTradeRequested=$false\n$script:closeResumeRequested=$false\n$trade.Add_Click({\n" + PS_LATCH + " if(Test-Path -LiteralPath $arkCloseLatch){RefreshUi;return}"),
  ("  $id=StartOriginal 'Trade'", "  $script:closeTradeRequested=$true\n  $id=StartOriginal 'Trade'"),
  ("$form.Add_FormClosed({$timer.Stop()})", UI_CLOSE + "$form.Add_FormClosed({$timer.Stop()})"),
  ("$review.Add_Click({\n try{\n", "$review.Add_Click({\n try{\n" + REVIEW_RESUME),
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
  ("$child=$null;$stop='';$exitCode=2", OPERATOR_WRAPPER + PS_LATCH + "if($env:ARK_NO11_WINDOW_RESUME_TOKEN){$arkCloseLatch=Join-Path (Split-Path -Parent $arkCloseLatch) ('WINDOW-CLOSE-'+$arkCloseDay+'.resume.stop')}\n$child=$null;$stop='';$exitCode=2"),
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

  })
  Need (@($processes | Where-Object {[string]::IsNullOrWhiteSpace([string]$_.CommandLine)}).Count -eq 0) 'CLOSE_PROCESS_UNREADABLE'
  $running=@($processes | Where-Object {
    $_.CommandLine -match 'Start-No11PreopenStandby[.]ps1|Start-No11UnifiedLauncher[.]ps1|Run-No11ReceivedSessionOperatorLive[.]ps1|no11_received_session_controller[.]py|no11_window_close_supervisor[.]py|Resume-No11SameSession[.]ps1|Probe-No11Chart50ContinuousReadOnly[.]ps1|Invoke-No11MsiiOrder' -and
    $_.CommandLine -notmatch 'no11_live_ui2_readonly[.]py'
  })
  if($script:closeTradeRequested -or $script:closeResumeRequested -or $pending -or $running.Count -gt 0){
   $answer=[System.Windows.Forms.MessageBox]::Show(
    (-join [char[]]@(0x41,0x52,0x4b,0x3092,0x505c,0x6b62,0x3057,0x307e,0x3059,0x304b,0xff1f,0x20,0x767a,0x6ce8,0x6e08,0x307f,0x306e,0x6ce8,0x6587,0x30fb,0x4fdd,0x6709,0x682a,0x306f,0x81ea,0x52d5,0x3067,0x53d6,0x308a,0x6d88,0x3057,0x30fb,0x58f2,0x5374,0x3057,0x307e,0x305b,0x3093,0x3002)),
    'ARK - STOP REQUEST',[System.Windows.Forms.MessageBoxButtons]::YesNo,[System.Windows.Forms.MessageBoxIcon]::Warning)
   if($answer -ne [System.Windows.Forms.DialogResult]::Yes){$eventArgs.Cancel=$true;return}
   $suffix=if($script:closeResumeRequested -or (Test-Path -LiteralPath (Join-Path $store ('WINDOW-CLOSE-'+$closeDay+'.resume.json')))){'.resume.stop'}else{'.stop'}
   $stopPath=Join-Path $store ('WINDOW-CLOSE-'+$closeDay+$suffix)
   try{
    $f=[IO.File]::Open($stopPath,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
    try{$data=[Text.Encoding]::ASCII.GetBytes('STOP'+[char]10);$f.Write($data,0,$data.Length);$f.Flush($true)}finally{$f.Dispose()}
   }catch [IO.IOException]{if(-not (Test-Path -LiteralPath $stopPath -PathType Leaf)){throw}}
  }else{
   # Preserve the already accepted idle OneClick confirmation. No latch is written.
   $answer=[System.Windows.Forms.MessageBox]::Show(
    'Close ARK OneClick?','ARK - CLOSE',
    [System.Windows.Forms.MessageBoxButtons]::YesNo,[System.Windows.Forms.MessageBoxIcon]::Question,
    [System.Windows.Forms.MessageBoxDefaultButton]::Button2)
   if($answer -ne [System.Windows.Forms.DialogResult]::Yes){$eventArgs.Cancel=$true;return}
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
   if($closeState -in @('STOPPED / RESUME CHECK REQUIRED','RESUME AVAILABLE')){
    $review.Text=if($closeState -ceq 'RESUME AVAILABLE'){'RESUME / SAME SESSION'}else{'CHECK RESUME / SAME SESSION'}
    $review.Enabled=$true
   }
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
REARM_EDITS = (
 ("          run_root, manual_confirmed=False, at=None, apply=False):",
  "          run_root, manual_confirmed=False, at=None, apply=False, voluntary_stop=False):"),
 ("        need(closed_collector_proven(last), \"RECOVERY_REQUIRES_CLOSED_COLLECTOR\")",
  "        need(closed_collector_proven(last), \"RECOVERY_REQUIRES_CLOSED_COLLECTOR\")\n        stop_sha = None\n        if voluntary_stop:\n            from no11_window_resume_gate import verified_stop\n            stop_sha = verified_stop(store, day, run, last)\n            if apply:\n                from no11_window_resume_gate import eligible\n                reviewed, _ = eligible(store, day, at)\n                need(reviewed['runRoot'] == str(run) and reviewed['attempt'] == attempts[-1].name, 'VOLUNTARY_REVIEW_CHANGED')"),
 ("            need(type(reasons) is list and bool(reasons) and\n                 set(reasons) <= SAFE_SOURCE_HALTS, \"NOT_SOURCE_ONLY_HALT\")",
  "            healthy_stop = voluntary_stop and reasons in (None, [])\n            need(healthy_stop or (type(reasons) is list and bool(reasons) and\n                 set(reasons) <= SAFE_SOURCE_HALTS), \"NOT_SOURCE_ONLY_HALT\")\n            if healthy_stop:\n                result.update(status='CLEAN_STOP_NATIVE_RESUME_READY' if apply else 'READ_ONLY_ELIGIBLE',\n                              matchedOrders=evaluation['matchedOrders'], matchedArkPositions=evaluation['matchedArkPositions'],\n                              resumeRun=str(run), collectorAttempt=attempts[-1].name,\n                              voluntaryStopSha256=stop_sha, observationSha256=observation_sha,\n                              entryHaltPreserved=True, exitOnlyContinuation=exit_only)\n                return result"),
 ("                          exitOnlyContinuation=exit_only)\n            if not apply:",
  "                          exitOnlyContinuation=exit_only)\n            if voluntary_stop:\n                result.update(collectorAttempt=attempts[-1].name, voluntaryStopSha256=stop_sha, observationSha256=observation_sha)\n            if not apply:"),
 ("    p.add_argument(\"--apply\", action=\"store_true\")",
  "    p.add_argument(\"--apply\", action=\"store_true\")\n    p.add_argument(\"--voluntary-stop\", action=\"store_true\")"),
 ("                       run_root=a.run, manual_confirmed=a.manual_confirmed, apply=a.apply)",
  "                       run_root=a.run, manual_confirmed=a.manual_confirmed, apply=a.apply, voluntary_stop=a.voluntary_stop)\n        if a.voluntary_stop and not a.apply and result.get('status') == 'READ_ONLY_ELIGIBLE':\n            from no11_window_resume_gate import preview_receipt, prefix\n            import uuid\n            at = now_jst()\n            receipt = preview_receipt(a.launcher_store, at.date().isoformat(), stop_sha=result['voluntaryStopSha256'],\n                run=result['resumeRun'], attempt=result['collectorAttempt'], observation_sha=result['observationSha256'], at=at)\n            f = prefix(a.launcher_store, at.date().isoformat())\n            with f.with_name(f.name + '-' + uuid.uuid4().hex + '.review.json').open('x', encoding='utf-8') as out:\n                json.dump(receipt, out, separators=(',', ':'))\n                out.write('\\n')"),
)

RESUME_EDITS = (
 (" [switch]$Apply,", " [switch]$Apply,\n [switch]$WindowCloseResume,\n [switch]$PreviewWindowClose,"),
 ("Need $Apply.IsPresent 'APPLY_EXPLICITLY_REQUIRED'", "Need ($Apply.IsPresent -or $PreviewWindowClose.IsPresent) 'APPLY_EXPLICITLY_REQUIRED'\nNeed (-not $PreviewWindowClose -or ($WindowCloseResume -and -not $Apply)) 'PREVIEW_FLAGS'"),
 ("[string]$_.CommandLine -match 'Run-No11ReceivedSessionOperatorLive|no11_received_session_controller|Probe-No11Chart50ContinuousReadOnly|Invoke-No11MsiiOrder'",
  "[string]$_.CommandLine -match 'Run-No11ReceivedSessionOperatorLive|no11_received_session_controller|Probe-No11Chart50ContinuousReadOnly|Invoke-No11MsiiOrder|no11_window_close_supervisor|Observe-No11AccountReadOnly'"),
 ("if($attempt.status -ceq 'CONNECTED'){", "if($WindowCloseResume){Need ($attempt.status -ceq 'CLOSED' -and $attempt.exitCode -eq 0) 'VOLUNTARY_STOP_NOT_CLOSED'}\nif($attempt.status -ceq 'CONNECTED'){"),
 ("$applyResult=@(& $python -B -X utf8 $rearmTool @arguments --apply)",
  "if($WindowCloseResume){$arguments+=@('--voluntary-stop')}\nif($PreviewWindowClose){\n $preview=@(& $python -B -X utf8 $rearmTool @arguments)\n Need ($LASTEXITCODE -eq 0 -and $preview.Count -eq 1) 'PREVIEW_NOT_ELIGIBLE'\n $checked=$preview[0]|ConvertFrom-Json\n Need ($checked.status -ceq 'READ_ONLY_ELIGIBLE' -and $checked.orderTransmission -eq $false) 'PREVIEW_NOT_ELIGIBLE'\n Write-Host 'NO11_WINDOW_RESUME=REVIEWED_AVAILABLE_NO_TRADE'\n return\n}\n$applyResult=@(& $python -B -X utf8 $rearmTool @arguments --apply)"),
 ("      $applied.status -in @('SOURCE_HALT_REARMED_FOR_NATIVE_RESUME','EXIT_ONLY_NATIVE_RESUME_READY')",
  "      $applied.status -in @('SOURCE_HALT_REARMED_FOR_NATIVE_RESUME','EXIT_ONLY_NATIVE_RESUME_READY','CLEAN_STOP_NATIVE_RESUME_READY')"),
 ("        $applied.entryHaltClearedAfterReconciliation -eq $true))) 'REARM_RESULT_INVALID'",
  "        $applied.entryHaltClearedAfterReconciliation -eq $true) -or\n       ($WindowCloseResume -and $applied.status -ceq 'CLEAN_STOP_NATIVE_RESUME_READY' -and $applied.entryHaltPreserved -eq $true))) 'REARM_RESULT_INVALID'"),
 ("$process=Start-Process -FilePath 'powershell.exe' -ArgumentList ($arguments -join ' ') -WorkingDirectory (Split-Path $native -Parent) -RedirectStandardOutput $log -RedirectStandardError $err -WindowStyle Hidden -PassThru",
  "$previousToken=[Environment]::GetEnvironmentVariable('ARK_NO11_WINDOW_RESUME_TOKEN','Process')\ntry{\n if($WindowCloseResume){\n  $permit=Join-Path $store ('WINDOW-CLOSE-'+$day+'.resume.json')\n  Need (-not (Test-Path -LiteralPath (Join-Path $store ('WINDOW-CLOSE-'+$day+'.resume.stop')))) 'RESUME_STOP_REQUESTED'\n  $proof=[ordered]@{schemaId='ARK_WINDOW_CLOSE_RESUME_PERMIT_V1';sessionDate=$day;token=$id;runRoot=$run;attempt=$attempts[-1].Name;originalStopSha256=$applied.voluntaryStopSha256;orderResendAllowed=$false}\n  $f=[IO.File]::Open($permit,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)\n  try{$raw=[Text.UTF8Encoding]::new($false).GetBytes(($proof|ConvertTo-Json -Compress)+[char]10);$f.Write($raw,0,$raw.Length);$f.Flush($true)}finally{$f.Dispose()}\n  [Environment]::SetEnvironmentVariable('ARK_NO11_WINDOW_RESUME_TOKEN',$id,'Process')\n }\n $process=Start-Process -FilePath 'powershell.exe' -ArgumentList ($arguments -join ' ') -WorkingDirectory (Split-Path $native -Parent) -RedirectStandardOutput $log -RedirectStandardError $err -WindowStyle Hidden -PassThru\n}finally{[Environment]::SetEnvironmentVariable('ARK_NO11_WINDOW_RESUME_TOKEN',$previousToken,'Process')}"),
)

REVIEW_RESUME = r"""
  $closeInfo=Join-Path $PSScriptRoot 'no11_window_close_display.py'
  Need (Test-Path -LiteralPath $closeInfo -PathType Leaf) 'WINDOW_CLOSE_DISPLAY_MISSING'
  $closeState=@(& $python -B -X utf8 $closeInfo --store $store)
  Need ($LASTEXITCODE -eq 0 -and $closeState.Count -eq 1) 'WINDOW_CLOSE_STATUS_UNVERIFIED'
  if($closeState[0] -in @('STOPPED / RESUME CHECK REQUIRED','RESUME AVAILABLE')){
   $resumeNow=($closeState[0] -ceq 'RESUME AVAILABLE')
   $tool=Join-Path $PSScriptRoot 'Resume-No11SameSession.ps1'
   Need (Test-Path -LiteralPath $tool -PathType Leaf) 'RESUME_COMPONENT_MISSING'
   $prompt=if($resumeNow){'Resume the SAME session now? Confirm current broker orders, executions and holdings. Existing orders are never resent.'}else{'Check whether SAME-session resume is available? Confirm current orders, executions and holdings in Market Speed II. This check does not start Trade.'}
   $answer=[System.Windows.Forms.MessageBox]::Show($prompt,'ARK - SAME SESSION',[System.Windows.Forms.MessageBoxButtons]::YesNo,[System.Windows.Forms.MessageBoxIcon]::Warning)
   if($answer -ne [System.Windows.Forms.DialogResult]::Yes){return}
   if($resumeNow){$script:closeResumeRequested=$true}
   $review.Enabled=$false
   $args=@('-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',(Quote $tool),'-WindowCloseResume','-IConfirmSameDayBrokerOrdersAndPositions')
   if($resumeNow){$args+=@('-Apply')}else{$args+=@('-PreviewWindowClose')}
   $out=LogFiles 'VoluntaryResume'
   [void](Start-Process -FilePath 'powershell.exe' -ArgumentList ($args -join ' ') -WorkingDirectory $PSScriptRoot -RedirectStandardOutput $out[0] -RedirectStandardError $out[1] -WindowStyle Hidden -PassThru)
   $status.Text=if($resumeNow){'RESUME REQUESTED - check logs'}else{'RESUME REVIEW REQUESTED - no Trade'}
   return
  }
  if($closeState[0] -ne 'NONE'){RefreshUi;return}
"""

EDITS = {
 REARM: REARM_EDITS,
 RESUME: RESUME_EDITS,
 UI: (
  ("  $review.Enabled=($s.PSObject.Properties.Name -contains 'runHealth' -and $s.runHealth.state -ne 'NO_RUN_POINTER')\n", "  $review.Enabled=($s.PSObject.Properties.Name -contains 'runHealth' -and $s.runHealth.state -ne 'NO_RUN_POINTER')\n" + STOP_DISPLAY),
  ("$trade.Add_Click({", "$script:closeTradeRequested=$false\n$script:closeResumeRequested=$false\n$trade.Add_Click({\n" + PS_LATCH + " if(Test-Path -LiteralPath $arkCloseLatch){RefreshUi;return}"),
  ("  $id=StartOriginal 'Trade'", "  $script:closeTradeRequested=$true\n  $id=StartOriginal 'Trade'"),
  ("$form.Add_FormClosed({$timer.Stop()})", UI_CLOSE + "$form.Add_FormClosed({$timer.Stop()})"),
  ("$review.Add_Click({\n try{\n", "$review.Add_Click({\n try{\n" + REVIEW_RESUME),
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
  ("$child=$null;$stop='';$exitCode=2", OPERATOR_WRAPPER + PS_LATCH + "if($env:ARK_NO11_WINDOW_RESUME_TOKEN){$arkCloseLatch=Join-Path (Split-Path -Parent $arkCloseLatch) ('WINDOW-CLOSE-'+$arkCloseDay+'.resume.stop')}\n$child=$null;$stop='';$exitCode=2"),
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
