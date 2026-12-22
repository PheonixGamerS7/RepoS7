#Requires -RunAsAdministrator
# Run: powershell -ExecutionPolicy Bypass -File printer_monitor.ps1
$ApiUrl = if ($env:PRINTER_API_URL) { $env:PRINTER_API_URL } else { 'http://localhost/printer_management/api.php' }
$ApiKey = $env:PRINTER_API_KEY
if ([string]::IsNullOrWhiteSpace($ApiKey) -or $ApiKey.Length -lt 32) {
    throw 'Set PRINTER_API_KEY to the same private 32+ character value configured in the web app .env file.'
}
$Log    = 'Microsoft-Windows-PrintService/Operational'
$State  = Join-Path $PSScriptRoot 'last_record.txt'

wevtutil sl $Log /e:true      # turn on print logging

if (Test-Path $State) { $last = [long](Get-Content $State) }
else {
    # First run: skip old jobs
    $newest = Get-WinEvent -FilterHashtable @{LogName=$Log; Id=307} -MaxEvents 1 -ErrorAction SilentlyContinue
    $last = if ($newest) { $newest.RecordId } else { 0 }
    Set-Content $State $last
}
Write-Host 'Printer monitoring started. Press Ctrl+C to stop.'

while ($true) {
    # Event 307 = "document printed"
    $events = Get-WinEvent -LogName $Log -FilterXPath "*[System[EventID=307 and EventRecordID>$last]]" -Oldest -ErrorAction SilentlyContinue
    foreach ($ev in $events) {
        $p = $ev.Properties
        $body = @{
            record_id = $ev.RecordId
            document  = [string]$p[1].Value
            user      = [string]$p[2].Value
            computer  = [string]$p[3].Value
            printer   = [string]$p[4].Value
            pages     = [int]$p[7].Value
            time      = $ev.TimeCreated.ToString('s')
        } | ConvertTo-Json
        try {
            Invoke-RestMethod $ApiUrl -Method Post -Headers @{ 'X-Api-Key' = $ApiKey } `
                -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body)) | Out-Null
        } catch {
            Write-Warning "Could not reach the server, will retry: $_"
            break
        }
        $last = $ev.RecordId
        Set-Content $State $last
        Write-Host "Logged: $($p[1].Value) ($($p[7].Value) pages)"
    }
    Start-Sleep -Seconds 3
}
