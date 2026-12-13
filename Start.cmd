@echo off
cd /d "%~dp0"
echo 1. Offline headset grid
echo 2. USB video grid
echo 3. SteamVR USB - seated experiment
echo 4. Return headset to Home
echo 5. SteamVR USB - VRChat controls
choice /c 12345 /n /m "Select 1-5: "
set mode=%errorlevel%
set "dev="
for /f "delims=" %%D in ('python -B -c "import link;print(link.devices())"') do set "dev=%%D"
if not defined dev goto offline
adb -s %dev% get-state 2>nul | findstr /x "device" >nul || goto offline
if "%mode%"=="4" (
 adb -s %dev% shell am force-stop local.neo1.usb
 goto end
)
adb -s %dev% install -r Neo1USB.apk || goto end
if "%mode%"=="1" (
 adb -s %dev% shell am force-stop local.neo1.usb
 adb -s %dev% shell am start -W -n local.neo1.usb/.Main --ez demo true
 timeout /t 5 >nul
 adb -s %dev% logcat -d -t 300 -s Neo1USB
)
if "%mode%"=="2" python -u stream.py --test 30
if "%mode%"=="5" (
 tasklist /FI "IMAGENAME eq vrserver.exe" |findstr /i vrserver.exe >nul && goto busy
 python -u stream.py --launch --viz --vrchat
)
if "%mode%"=="3" (
 tasklist /FI "IMAGENAME eq vrserver.exe" |findstr /i vrserver.exe >nul && goto busy
 python -u stream.py --launch
)
goto end
:busy
echo Exit SteamVR before using the isolated test configuration.
goto end
:offline
echo USB offline. Wake Neo 1 and reconnect USB with debugging enabled.
:end
pause
