param([string]$OutDir = "$PSScriptRoot\bin",[switch]$Test)
$ErrorActionPreference='Stop'
$fx="$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
$dest=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutDir)
[IO.Directory]::CreateDirectory($dest) | Out-Null
$refs='System','System.Core','System.Security','System.Xaml','System.Xml','System.Web.Extensions','System.Windows.Forms','System.Drawing','WPF\WindowsBase','WPF\PresentationFramework','WPF\PresentationCore' | ForEach-Object {"/r:$fx\$_.dll"}
function Compile { & "$fx\csc.exe" /nologo /platform:x64 /optimize+ /codepage:65001 /utf8output $refs @args; if($LASTEXITCODE){throw 'Compilation failed'} }
Push-Location $PSScriptRoot
try {
  [IO.Directory]::CreateDirectory("$PSScriptRoot\checks") | Out-Null
  Compile /target:exe /define:BUILD_ICON /out:checks\MakeIcon.exe Mark.cs
  & .\checks\MakeIcon.exe
  if($LASTEXITCODE){throw 'Icon failed'}
  $src=@('Mark.cs','Halo.cs','Plus.cs','Pilot.cs' ,'Extras.cs','Host.cs','/resource:Float.xaml,Float.xaml','/resource:App.ico,App.ico','/win32icon:App.ico','/win32manifest:app.manifest')
  $ink=@(); if(Test-Path -LiteralPath Overlay.cs){$ink=@('/define:OVERLAY','Overlay.cs')}
  Compile /target:winexe "/out:$dest\Grass.exe" @ink @src
  Compile /target:exe "/out:$dest\StartApps.exe" /r:Microsoft.CSharp.dll StartApps.cs
  $meta='Foundation','Graphics','Storage','Globalization','Media' | ForEach-Object {"/r:$env:windir\System32\WinMetadata\Windows.$_.winmd"}
  Compile /target:exe "/out:$dest\Locator.exe" "/r:$fx\WPF\UIAutomationClient.dll" "/r:$fx\WPF\UIAutomationTypes.dll" "/r:$fx\System.Runtime.dll" "/r:$fx\System.Runtime.WindowsRuntime.dll" "/r:$fx\System.Runtime.InteropServices.WindowsRuntime.dll" "/r:$fx\System.Threading.Tasks.dll" "/r:$fx\System.Collections.dll" "/r:$fx\System.Threading.dll" @meta /win32manifest:app.manifest Locator.cs
  if($Test){
    $lab="$PSScriptRoot\checks"
    [IO.Directory]::CreateDirectory("$lab\runtime") | Out-Null
    [IO.Directory]::CreateDirectory("$lab\engine") | Out-Null
    [IO.File]::WriteAllText("$lab\engine\host.py",'# mock path only')
    Compile /target:exe "/out:$lab\runtime\python.exe" Mock.cs
    Compile /target:exe /main:Fusion.Checks "/out:$lab\Checks.exe" @src Checks.cs
    & "$lab\Checks.exe"
    if($LASTEXITCODE){throw 'Checks failed'}
  }
} finally { Pop-Location }




