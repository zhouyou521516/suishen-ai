param(
    [Parameter(Mandatory = $true)][string]$Path,
    [string]$Culture = "zh-CN"
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

try {
    Add-Type -AssemblyName System.Speech
    $cultureInfo = [System.Globalization.CultureInfo]::GetCultureInfo($Culture)
    $recognizer = New-Object System.Speech.Recognition.SpeechRecognitionEngine($cultureInfo)
    $recognizer.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
    $recognizer.SetInputToWaveFile($Path)

    $parts = New-Object System.Collections.Generic.List[string]
    $confidence = New-Object System.Collections.Generic.List[double]
    while ($true) {
        try {
            $result = $recognizer.Recognize()
        }
        catch {
            break
        }
        if ($null -eq $result) {
            break
        }
        if (-not [string]::IsNullOrWhiteSpace($result.Text)) {
            $parts.Add($result.Text.Trim())
            $confidence.Add([double]$result.Confidence)
        }
    }
    $recognizer.Dispose()

    if ($parts.Count -eq 0) {
        @{ ok = $false; error = "No speech recognized" } | ConvertTo-Json -Compress
        exit 0
    }

    $avg = 0.0
    if ($confidence.Count -gt 0) {
        $avg = ($confidence | Measure-Object -Average).Average
    }
    @{
        ok = $true
        text = ($parts -join ", ")
        confidence = [Math]::Round($avg, 4)
    } | ConvertTo-Json -Compress
}
catch {
    @{
        ok = $false
        error = $_.Exception.Message
    } | ConvertTo-Json -Compress
    exit 1
}
