$ErrorActionPreference='Stop'
Set-Location "$PSScriptRoot\.."
& .\desktop\receiver.ps1 -Release
$dir="out\stage-$([Guid]::NewGuid().ToString('N'))\NeoLink"
New-Item -ItemType Directory -Force release | Out-Null
$data="$dir\data"
$zip='out\python-embed.zip'
if(!(Test-Path $zip)){throw 'Missing Python embedded runtime archive'}
foreach($sub in 'runtime','tools','out','driver\bin\win64'){New-Item -ItemType Directory -Force "$data\$sub" | Out-Null}
Copy-Item NeoLink.exe,desktop\使用说明.txt $dir
Copy-Item desktop\hotspot.ps1,Neo1USB.apk,receiver.json,link.py,wireless.py,stream.py,optical.py,viz.py,vrchat_pad.py,pc\LICENSE.openvr $data
Copy-Item desktop\Camera.cmd,docs\markers.html,docs\定位说明.txt $dir
if(Test-Path out\visionlocal\cv2){
    robocopy out\visionlocal "$data\visionlib" /E /XD __pycache__ tests /XF *.pyc /NFL /NDL /NJH /NJS
    if($LASTEXITCODE -ge 8){throw 'Camera runtime copy failed'}
}else{throw 'Install NumPy + OpenCV for embedded Python in out\visionlocal first'}
Copy-Item driver\driver.vrdrivermanifest "$data\driver"
Copy-Item out\portable\driver_neo1usb.dll "$data\driver\bin\win64"
Copy-Item out\mirror.exe "$data\out"
$adb=Split-Path (Get-Command adb.exe).Source
foreach($f in 'adb.exe','AdbWinApi.dll','AdbWinUsbApi.dll','libwinpthread-1.dll','NOTICE.txt','source.properties'){Copy-Item "$adb\$f" "$data\tools"}
$ff='D:\ffmpeg\ffmpeg-8.0.1-essentials_build'
Copy-Item "$ff\bin\ffmpeg.exe","$ff\LICENSE","$ff\README.txt" "$data\tools"
Expand-Archive -LiteralPath $zip -DestinationPath "$data\runtime" -Force
if((Get-AuthenticodeSignature "$data\runtime\python.exe").Status -ne "Valid"){Write-Warning 'Check Python signature'}
"python312.zip`r`n.`r`n..`r`n" | Set-Content "$data\runtime\python312._pth" -Encoding ascii
& "$data\runtime\python.exe" -B -X utf8 -c "import sys,link,stream,viz,vrchat_pad,optical;sys.path.insert(0,str(link.ROOT/'visionlib'));import cv2,numpy;optical.detector_for(cv2);print(sys.version,link.FF)"
if($LASTEXITCODE){throw 'Runtime self test failed'}
& "$data\tools\ffmpeg.exe" -hide_banner -loglevel error -f lavfi -i color=size=1728x960 -frames:v 1 -c:v libx264 -f null -
if($LASTEXITCODE){throw 'Encoder self test failed'}
& "$data\tools\adb.exe" version
if($LASTEXITCODE){throw 'ADB self test failed'}
if((Get-ChildItem "$data\out" -Recurse -File | Where-Object {$_.Name -ne 'mirror.exe'})){throw 'Refusing to package runtime state. Use a clean release folder.'}
Compress-Archive -Path $dir -DestinationPath 'release\NeoLink-0.6.2-Windows-x64.zip' -Force -CompressionLevel Fastest
Get-Item release\*.zip | Format-Table FullName,Length
Write-Output "Clean package built from $dir"
