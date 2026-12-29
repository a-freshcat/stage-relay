param(
 [ValidateSet('Probe','SelectOnly','Dispatch')][string]$Mode='Probe',
 [string]$Project,
 [string]$Model
)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, WindowsBase, System.Windows.Forms
Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class SRWindow {
 [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
 [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
 [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
 [DllImport("user32.dll")] public static extern bool ShowWindowAsync(IntPtr h, int n);
 [StructLayout(LayoutKind.Sequential)] struct K { public ushort vk, scan; public uint flags,time; public UIntPtr extra; }
 [StructLayout(LayoutKind.Sequential)] struct M { public int x,y; public uint data,flags,time; public UIntPtr extra; }
 [StructLayout(LayoutKind.Explicit)] struct U { [FieldOffset(0)] public K key; [FieldOffset(0)] public M mouse; }
 [StructLayout(LayoutKind.Sequential)] struct I { public uint type; public U data; }
 [DllImport("user32.dll", SetLastError=true)] static extern uint SendInput(uint count, I[] inputs, int size);
 public static bool TypeLiteral(IntPtr expected, string text) {
   if(GetForegroundWindow()!=expected) return false;
   I[] a=new I[text.Length*2];
   for(int i=0;i<text.Length;i++) {
     a[2*i].type=1; a[2*i].data.key.scan=text[i]; a[2*i].data.key.flags=4;
     a[2*i+1]=a[2*i]; a[2*i+1].data.key.flags=6;
   }
   return SendInput((uint)a.Length,a,Marshal.SizeOf(typeof(I)))==a.Length;
 }
}
'@
$A=[Windows.Automation.AutomationElement]
$all=[Windows.Automation.Condition]::TrueCondition
$desc=[Windows.Automation.TreeScope]::Descendants
$exe=Join-Path $env:LOCALAPPDATA 'Programs\antigravity\Antigravity.exe'
$windows=@(Get-Process Antigravity -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 -and $_.Path -eq $exe })
if($windows.Count -ne 1){throw 'Open a single Antigravity Desktop window.'}
$hwnd=$windows[0].MainWindowHandle
$root=$A::FromHandle($hwnd)
function Find-Ui([string]$name,[switch]$Prefix){
 $root.FindAll($desc,$all) | Where-Object { $_.Current.IsEnabled -and -not $_.Current.IsOffscreen -and $(if($Prefix){$_.Current.Name.StartsWith($name,[StringComparison]::Ordinal)}else{$_.Current.Name -ceq $name}) }
}
function One-Ui([string]$name,[switch]$Prefix){
 $v=@(Find-Ui $name -Prefix:$Prefix)
 if($v.Count -ne 1){throw ('Cannot verify visible Antigravity control: '+$name)}
 $v[0]
}
function Foreground { if([SRWindow]::GetForegroundWindow() -ne $hwnd){throw 'Antigravity lost foreground; no auto retry.'} }
function Hit($e,[switch]$TabKey) {
 Foreground
 $pattern=$null
 if(-not $TabKey -and $e.TryGetCurrentPattern([Windows.Automation.InvokePattern]::Pattern,[ref]$pattern)){$pattern.Invoke();return}
 $e.SetFocus()
 Foreground
 [Windows.Forms.SendKeys]::SendWait('{ENTER}')
}
function Check-Project {
 [void](One-Ui ('Select project, current: '+$Project))
 [void](One-Ui 'Where the agent runs, current: This Computer')
}
function Poll-Ui([string]$name,[switch]$Prefix) {
 for($n=0;$n -lt 12;$n++){ Foreground; $x=@(Find-Ui $name -Prefix:$Prefix); if($x.Count -eq 1){return $x[0]}; Start-Sleep -Milliseconds 100 }
 throw ('Antigravity did not show: '+$name)
}
if($Mode -eq 'Probe'){
 $root.FindAll($desc,$all) | ForEach-Object {$_.Current.ControlType.ProgrammaticName + " | on-screen=" + (-not $_.Current.IsOffscreen) + " | " + $_.Current.Name} | Where-Object {$_ -match 'Select project, current:|Select model, current:|Message input|Where the agent runs|Project:|Ask anything|New Conversation'} | Select-Object -Unique
 exit
}
$effortPattern='Extra High|XHigh|Minimal|Low|Medium|High|None'
$familiesPattern="^((?:Gemini|Claude|GPT)[A-Za-z0-9 .+/-]*?) ($effortPattern)(?: |$)"
function MenuElements($menu) {
 $menu.FindAll($desc,$all) | Where-Object {$_.Current.IsEnabled -and -not $_.Current.IsOffscreen}
}
function MainMenu {
 $button=One-Ui 'Select model, current: ' -Prefix
 Hit $button
 for($i=0;$i -lt 15;$i++){
  Foreground
  $list=@(Find-Ui 'Select model, current: ' -Prefix | Where-Object {$_.Current.ControlType -eq [Windows.Automation.ControlType]::Menu})
  if($list.Count -eq 1){return $list[0]}
  Start-Sleep -Milliseconds 75
 }
 throw 'No visible native model menu.'
}
function Open-Efforts($item){
 Foreground
 $name=$item.Current.Name
 $item.SetFocus()
 Foreground
 [Windows.Forms.SendKeys]::SendWait('{RIGHT}')
 for($i=0;$i -lt 15;$i++){
  Foreground
  $list=@(Find-Ui $name | Where-Object {$_.Current.ControlType -eq [Windows.Automation.ControlType]::Menu})
  if($list.Count -eq 1){return $list[0]}
  Start-Sleep -Milliseconds 75
 }
 throw 'The model has no readable effort submenu.'
}
function Get-EffortControls($menu){
 MenuElements $menu | Where-Object {
  $_.Current.Name -match "^($effortPattern)$" -and $_.Current.ControlType.ProgrammaticName -match 'RadioButton|MenuItem'
 }
}
if($Project -notmatch '^[A-Za-z0-9_.-]{1,80}$'){throw 'Unverified desktop target.'}
if($Model -notmatch $familiesPattern -or $Model.Length -gt 120){throw 'Unverified desktop model.'}
$marker=$null
if($Mode -eq 'Dispatch'){
 $marker=[Console]::ReadLine()
 if($marker -notmatch '^SR-DESKTOP-ORDER-V2 [0-9a-f]{32} [0-9a-f]{48}$'){throw 'Invalid opaque marker.'}
}
if([SRWindow]::IsIconic($hwnd)){[void][SRWindow]::ShowWindowAsync($hwnd,9)}
[void][SRWindow]::SetForegroundWindow($hwnd)
Start-Sleep -Milliseconds 150
Foreground
if(@(Find-Ui ('Select project, current: '+$Project)).Count -ne 1){
 [void](One-Ui ('Project: '+$Project))
 if(@(Find-Ui 'Send message').Count -or @(Find-Ui 'Stop generating').Count){throw 'Current Antigravity conversation is busy or has a draft.'}
 $new=@(Find-Ui 'New Conversation' | Where-Object { $_.Current.ControlType -eq [Windows.Automation.ControlType]::Hyperlink })
 if($new.Count -ne 1){throw 'Could not find a unique new conversation control.'}
 Hit $new[0]
 [void](Poll-Ui ('Select project, current: '+$Project))
}
Check-Project
[void](One-Ui 'Ask anything, @ to mention, / for actions')
if(@(Find-Ui 'Send message').Count){throw 'Antigravity has a draft; no text was entered.'}
$selected='Select model, current: '+$Model
if(@(Find-Ui $selected).Count -ne 1){
 $null=$Model -match $familiesPattern
 $family=$Matches[1]
 $wantedEffort=$Matches[2]
 $top=MainMenu
 $choices=@(MenuElements $top | Where-Object {$_.Current.ControlType -eq [Windows.Automation.ControlType]::MenuItem -and $_.Current.Name -match $familiesPattern -and $Matches[1] -ceq $family})
 if($choices.Count -ne 1){throw 'Model family is no longer available.'}
 $sub=Open-Efforts $choices[0]
 $effortChoice=@(Get-EffortControls $sub | Where-Object {$_.Current.Name -ceq $wantedEffort -or ($wantedEffort -eq 'Extra High' -and $_.Current.Name -ceq 'XHigh')})
 if($effortChoice.Count -ne 1){throw 'Model effort is no longer available.'}
 Hit $effortChoice[0] -TabKey
 [void](Poll-Ui $selected)
}
Check-Project
if($Mode -eq 'SelectOnly'){'MODEL_SELECTED'; exit}
if(@(Find-Ui 'Send message').Count){throw 'Antigravity has a draft; no text was entered.'}
$edit=One-Ui 'Message input'
$edit.SetFocus()
Foreground
if(-not $A::FocusedElement.Current.Name.Equals('Message input')){throw 'Antigravity composer focus could not be verified.'}
if(-not [SRWindow]::TypeLiteral($hwnd,$marker)){throw 'Literal input was refused; not sent.'}
$null=Poll-Ui 'Send message'
Check-Project
[void](One-Ui $selected)
Foreground
$focused=$A::FocusedElement
$valuePattern=$null
if($focused.TryGetCurrentPattern([Windows.Automation.ValuePattern]::Pattern,[ref]$valuePattern)){
 $matched=$valuePattern.Current.Value.Trim() -ceq $marker
}else{$matched=$false}
if(-not $matched -and @(Find-Ui $marker).Count -ne 1){throw 'Draft could not be authenticated; not sent.'}
[Windows.Forms.SendKeys]::SendWait('{ENTER}')
'MARKER_SENT'
