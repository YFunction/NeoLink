param([switch]$AppOnly,[switch]$PCOnly)
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
function Invoke-BuildStep($program,[string[]]$arguments){
    $old=$ErrorActionPreference
    $ErrorActionPreference='Continue'
    try { & $program @arguments } finally { $ErrorActionPreference=$old }
    if($LASTEXITCODE -ne 0){throw "Build failed ($LASTEXITCODE) $program"}
}
if(!$PCOnly){
    $jdk='C:\Program Files\Java\jdk-21\bin'
    $sdk=if($env:ANDROID_HOME){$env:ANDROID_HOME}else{Join-Path $env:LOCALAPPDATA 'Android\Sdk'}
    if(!(Test-Path 'app\libs\pvr_classes.jar')){throw 'Place the Pico SDK pvr_classes.jar in app/libs before building.'}
    $tools="$sdk\build-tools\35.0.1"
    $android="$sdk\platforms\android-35\android.jar"
    New-Item -ItemType Directory -Force -Path out\classes | Out-Null
    Invoke-BuildStep "$tools\aapt2.exe" @('compile','--dir','app\res','-o','out\resources.zip')
    Invoke-BuildStep "$tools\aapt2.exe" @('link','out\resources.zip','-I',$android,'--manifest','app\AndroidManifest.xml','-o','out\base.apk')
    Invoke-BuildStep "$jdk\javac.exe" @('-encoding','UTF-8','--release','8','-Xlint:-options','-cp',"$android;app\libs\pvr_classes.jar",'-d','out\classes','app\Main.java','app\Discovery.java')
    Invoke-BuildStep "$jdk\jar.exe" @('cf','out\app.jar','-C','out\classes','.')
    Invoke-BuildStep "$jdk\java.exe" @('-cp',"$tools\lib\d8.jar",'com.android.tools.r8.D8','--lib',$android,'--min-api','24','--output','out','out\app.jar','app\libs\pvr_classes.jar')
    Invoke-BuildStep "$jdk\jar.exe" @('uf','out\base.apk','-C','out','classes.dex','-C','out','assets')
    Invoke-BuildStep "$tools\zipalign.exe" @('-f','4','out\base.apk','out\aligned.apk')
    if(!(Test-Path 'out\local.jks')){
        Invoke-BuildStep "$jdk\keytool.exe" @('-genkeypair','-keystore','out\local.jks','-alias','neo1','-dname','CN=Local Neo1 Test','-keyalg','RSA','-validity','3650','-storepass','android','-keypass','android')
    }
    Invoke-BuildStep "$jdk\java.exe" @('-jar',"$tools\lib\apksigner.jar",'sign','--ks','out\local.jks','--ks-pass','pass:android','--out','Neo1USB.apk','out\aligned.apk')
    Invoke-BuildStep "$jdk\java.exe" @('-jar',"$tools\lib\apksigner.jar",'verify','--verbose','Neo1USB.apk')
    & .\desktop\receiver.ps1
}
if(!$AppOnly){
    New-Item -ItemType Directory -Force -Path driver\bin\win64,out\portable | Out-Null
    # MSVC x64 passes hidden struct output AFTER this, unlike GCC.
    (Get-Content pc\openvr_driver.h -Raw).Replace("virtual DriverPose_t GetPose()","virtual DriverPose_t* GetPose(DriverPose_t*)").Replace("virtual DistortionCoordinates_t ComputeDistortion( EVREye","virtual DistortionCoordinates_t* ComputeDistortion( DistortionCoordinates_t*, EVREye") | Set-Content out\driver_abi.h -Encoding utf8
    $busy=Get-Process vrserver -ErrorAction SilentlyContinue
    if($busy){ throw 'vrserver.exe is running and locks driver_neo1usb.dll. Exit SteamVR, then rebuild.' }
    Invoke-BuildStep 'g++.exe' @('-std=c++17','-O2','-shared','-static','-o','driver\bin\win64\driver_neo1usb.dll','pc\driver.cpp','-ld3d11','-ldxgi','-ldxguid')

    $dll="D:\Program Files(x86)\steam\steamapps\common\SteamVR\bin\win64\openvr_api.dll"
    foreach($name in @("mirror","scene")){
        Invoke-BuildStep "g++.exe" @("-std=c++17","-O2","-static","-o","out\$name.exe","pc\$name.cpp",$dll,"-ld3d11","-ldxgi","-ldxguid","-lwinmm")
    }
}
