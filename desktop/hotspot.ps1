Add-Type -AssemblyName System.Runtime.WindowsRuntime
$profiles=[Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]::GetConnectionProfiles()
$type=[Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]
$ErrorActionPreference='Stop'
$ids=@(Get-NetAdapter -Physical | Where-Object Status -eq 'Up' | ForEach-Object {[guid]$_.InterfaceGuid})
$source=$profiles | Where-Object {$_.NetworkAdapter -and $ids -contains $_.NetworkAdapter.NetworkAdapterId -and $_.GetNetworkConnectivityLevel() -ne 'None'} | Sort-Object IsWlanConnectionProfile | Select-Object -First 1
if(!$source){throw 'No connected physical adapter'}
$manager=$type::CreateFromConnectionProfile($source)
if($manager.TetheringOperationalState -eq 'Off'){
    $op=$manager.StartTetheringAsync()
    for($i=0;$i -lt 24;$i++){
        Start-Sleep -Milliseconds 500
        if($manager.TetheringOperationalState -eq 'On'){break}
    }
}
if($manager.TetheringOperationalState -ne 'On'){throw 'Check Windows mobile hotspot settings'}
[Console]::OutputEncoding=[Text.Encoding]::UTF8
[Console]::WriteLine($manager.GetCurrentAccessPointConfiguration().Ssid)
