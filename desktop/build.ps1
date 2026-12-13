$ErrorActionPreference='Stop'
Set-Location "$PSScriptRoot\.."
$net="$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
& "$net\csc.exe" /nologo /target:winexe /platform:x64 /codepage:65001 /out:NeoLink.exe /resource:desktop\Main.xaml,main.xaml "/r:$net\WPF\WindowsBase.dll" "/r:$net\WPF\PresentationCore.dll" "/r:$net\WPF\PresentationFramework.dll" /r:Microsoft.VisualBasic.dll /r:System.Xaml.dll /r:System.Windows.Forms.dll desktop\App.cs
if($LASTEXITCODE){throw 'UI build failed'}
& g++.exe -std=c++17 -O2 -shared -static -o out/portable/driver_neo1usb.dll pc/driver.cpp -ld3d11 -ldxgi -ldxguid
if($LASTEXITCODE){throw 'Portable driver build failed'}

$vrBin = (& python -B -c "import link;print((link.steamvr() or link.Path('D:/Program Files(x86)/steam/steamapps/common/SteamVR'))/'bin/win64/openvr_api.dll')")
if(!(Test-Path $vrBin)){throw 'Missing OpenVR library'}
& g++.exe -std=c++17 -O2 -static -o out/mirror.exe pc/mirror.cpp $vrBin -ld3d11 -ldxgi -ldxguid -lwinmm
if($LASTEXITCODE){throw 'Mirror build failed'}

