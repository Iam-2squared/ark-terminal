# Stop-only preview. Never overwrites the installed launcher, starts an engine,
# modifies approval/standby evidence, or grants a resume.
param(
 [Parameter(Mandatory=$true)][string]$Source,
 [Parameter(Mandatory=$true)][string]$Native,
 [Parameter(Mandatory=$true)][string]$Output
)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
function Need($ok,$reason){if(-not $ok){throw $reason}}
function Blob($p){$v= & git hash-object --no-filters -- $p; Need ($LASTEXITCODE -eq 0) 'HASH_FAILED'; return [string]$v}
Need ((Blob $Source) -ceq '2f6bad906d9300d261d04d390a2903e9182c9fed') 'ONECLICK_SOURCE_CHANGED'
Need ((Blob $Native) -ceq '7500862f4819b8b7f05055acab79bddcefd4561f') 'NATIVE_SOURCE_CHANGED'
$enc=[Text.UTF8Encoding]::new($false,$true)
$original=$enc.GetString([IO.File]::ReadAllBytes($Source))
$anchor='$form.Add_FormClosed({$timer.Stop()})'
Need ([regex]::Matches($original,[regex]::Escape($anchor)).Count -eq 1) 'CLOSE_ANCHOR_NOT_UNIQUE'
Need (-not $original.Contains('.Add_FormClosing(')) 'EXISTING_CLOSE_HANDLER'
$handler=@'
# ARK_STOP_ONLY_CLOSE_V1
$form.Add_FormClosing({
 param($sender,$e)
 if($e.CloseReason -ne [System.Windows.Forms.CloseReason]::UserClosing){return}
 $e.Cancel=$true
 $answer=[System.Windows.Forms.MessageBox]::Show(
  'Close ARK and request a normal engine stop if needed? Existing broker orders and holdings are NOT cancelled or liquidated.','ARK - STOP / CLOSE',
  [System.Windows.Forms.MessageBoxButtons]::YesNo,
  [System.Windows.Forms.MessageBoxIcon]::Warning)
 if($answer -ne [System.Windows.Forms.DialogResult]::Yes){return}
 try{
  $active=@(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object {
   $_.ProcessId -ne $PID -and $_.CommandLine -match 'Start-No11PreopenStandby[.]ps1|Start-No11UnifiedLauncher[.]ps1|Run-No11ReceivedSessionOperatorLive[.]ps1|no11_received_session_controller[.]py|no11_broker|automatic_morning[.]py|no11.*collector' -and
   $_.CommandLine -notmatch 'no11_live_ui2_readonly[.]py'
  })
  if($active.Count -eq 0){
   $e.Cancel=$false
   return
  }
  if(@($active | Where-Object {$_.CommandLine -match 'Start-No11PreopenStandby[.]ps1'}).Count -gt 0){
   [void][System.Windows.Forms.MessageBox]::Show('A standby worker is present. Closing is blocked; standby termination is not verified.')
   return
  }
  $stopOutput=@(& powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $launcher -Mode Stop -IUnderstandStopDoesNotCancelOrders 2>&1)
  if($LASTEXITCODE -eq 0 -and $stopOutput -contains 'NO11_UNIFIED_ENGINE_STOP=REQUESTED_NOT_ACKNOWLEDGED'){
   $status.Text='STOP REQUESTED / NOT YET ACKNOWLEDGED'
   [void][System.Windows.Forms.MessageBox]::Show('Stop requested. Window remains open. Check broker orders and holdings separately. Close again after the engine exits.')
  }else{
   [void][System.Windows.Forms.MessageBox]::Show('Stop not verified. Window remains open. Check existing stop evidence and engine status.')
  }
 }catch{
  [void][System.Windows.Forms.MessageBox]::Show('Stop state could not be verified. Window remains open.')
 }
})
'@
$newline=if($original.Contains([string]([char]13)+[char]10)){[string]([char]13)+[char]10}else{[string][char]10}
$handler=$handler -replace '\r?\n',$newline
$preview=$original.Replace($anchor,$handler+$newline+$anchor)
$tokens=$null;$errors=$null
[void][System.Management.Automation.Language.Parser]::ParseInput($preview,[ref]$tokens,[ref]$errors)
Need ($errors.Count -eq 0) 'PREVIEW_SYNTAX_INVALID'
$dest=[IO.Path]::GetFullPath($Output)
$temp=[IO.Path]::GetFullPath($env:TEMP).TrimEnd('\')+'\'
Need ($dest.StartsWith($temp,[StringComparison]::OrdinalIgnoreCase)) 'TEMP_OUTPUT_ONLY'
Need (-not (Test-Path -LiteralPath $dest)) 'OUTPUT_ALREADY_EXISTS'
$f=[IO.File]::Open($dest,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
try{$bytes=$enc.GetBytes($preview);$f.Write($bytes,0,$bytes.Length);$f.Flush($true)}finally{$f.Dispose()}
Write-Host 'ARK_STOP_ONLY_CLOSE_PREVIEW=PARSED'
Write-Host ('PREVIEW='+$dest)
Write-Host 'INSTALLED_SOURCE_UNCHANGED=True'
Write-Host 'ORDER_TRANSMISSION=False'
