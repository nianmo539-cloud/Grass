$ErrorActionPreference='Stop'
$fx="$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
$refs='System','System.Core','System.Security','System.Xaml','System.Xml','System.Web.Extensions','System.Windows.Forms','System.Drawing','WPF\WindowsBase','WPF\PresentationFramework','WPF\PresentationCore' | ForEach-Object {"/r:$fx\$_.dll"}
& "$fx\csc.exe" /nologo /platform:x64 /optimize+ /codepage:65001 /utf8output $refs /target:exe /main:Fusion.Film /out:promo\Film.exe ui\Pilot.cs ui\Host.cs ui\Mark.cs ui\Halo.cs ui\Plus.cs ui\Extras.cs /resource:ui\Float.xaml,Float.xaml /resource:ui\App.ico,App.ico promo\Film.cs
if($LASTEXITCODE){throw 'Film compilation'}
$ff=(ls promo-deps\imageio_ffmpeg\binaries\*.exe)[0].FullName
& ./promo/Film.exe $ff demo
if($LASTEXITCODE){throw 'preview'}
& ./promo/Film.exe $ff
if($LASTEXITCODE){throw 'animation'}
$inputArgs=@('-i','promo/silent.mp4');$mix='';$refs='';$at=350,5150,11250,18250,24250,31500
for($i=0;$i -lt 6;$i++){ $inputArgs+=@('-i',"promo/voice$i.wav");$mix+="[$($i+1):a]atempo=1.06,adelay=$($at[$i]):all=1[a$i];";$refs+="[a$i]" }
$mix+=$refs+'amix=inputs=6:normalize=0,highpass=f=60,alimiter=limit=0.91,apad,atrim=duration=36[vo]'
& $ff -loglevel error -y @inputArgs -filter_complex $mix -map '0:v' -map '[vo]' -c:v copy -c:a aac -b:a 160k -ar 48000 -movflags faststart promo/Grass-1.0.mp4
if($LASTEXITCODE){throw 'audio'}
