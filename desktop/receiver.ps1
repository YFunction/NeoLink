param([switch]$Release)
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot
$sdk=if($env:ANDROID_HOME){$env:ANDROID_HOME}else{Join-Path $env:LOCALAPPDATA 'Android\Sdk'}
$tools="$sdk\build-tools\35.0.1"
$apk=Join-Path $root 'Neo1USB.apk'
$cert=& 'C:\Program Files\Java\jdk-21\bin\java.exe' -jar "$tools\lib\apksigner.jar" verify --print-certs $apk
if($LASTEXITCODE -ne 0){throw 'APK signature verification failed'}
if($Release -and !($cert -match 'certificate SHA-256 digest: 1a048b8b3d46bc439bc242ee4804afc52074c6c98db05ac7609e7aa5aeb613bc$')){
    throw 'Unexpected signing certificate. Use the original private signing key to keep updates compatible.'
}
$badging=& "$tools\aapt2.exe" dump badging $apk
if($LASTEXITCODE -ne 0 -or $badging[0] -notmatch "^package: name='local\.neo1\.usb' versionCode='(\d+)' versionName='([a-zA-Z0-9.+-]+)'"){
    throw 'Invalid receiver package'
}
$code=[int]$Matches[1]
$name=$Matches[2]
$manifest=([xml](Get-Content "$root\app\AndroidManifest.xml" -Raw)).manifest
if($code -ne $manifest.versionCode -or $name -ne $manifest.versionName){throw 'Rebuild the APK before packaging'}
@{code=$code;name=$name;sha256=(Get-FileHash $apk -Algorithm SHA256).Hash.ToLowerInvariant()} | ConvertTo-Json | Set-Content "$root\receiver.json" -Encoding ascii
