param(
    [Parameter(Mandatory = $true)][string]$TextPath,
    [Parameter(Mandatory = $true)][string]$OutPath,
    [string]$Voice = "Microsoft Yaoyao",
    [int]$Rate = 1
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$text = Get-Content -LiteralPath $TextPath -Raw -Encoding UTF8
$speakingRate = 1.0 + ([Math]::Max(-10, [Math]::Min(10, $Rate)) * 0.05)

try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media, ContentType = WindowsRuntime]
    $null = [Windows.Storage.Streams.DataReader, Windows.Storage, ContentType = WindowsRuntime]
    $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() |
        Where-Object {
            $_.Name -eq "AsTask" -and
            $_.GetParameters().Count -eq 1 -and
            $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
        })[0]
    function Await-WinRt($operation, $resultType) {
        $method = $asTaskGeneric.MakeGenericMethod($resultType)
        $task = $method.Invoke($null, @($operation))
        $task.Wait(-1) | Out-Null
        return $task.Result
    }

    $synth = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::new()
    $voices = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices
    $selected = $voices | Where-Object { $_.DisplayName -eq $Voice } | Select-Object -First 1
    if (-not $selected) {
        $selected = $voices | Where-Object { $_.DisplayName -eq "Microsoft Huihui" } | Select-Object -First 1
    }
    if (-not $selected) {
        $selected = $voices | Where-Object { $_.Language -eq "zh-CN" } | Select-Object -First 1
    }
    if ($selected) {
        $synth.Voice = $selected
    }
    $synth.Options.SpeakingRate = [Math]::Max(0.5, [Math]::Min(1.8, $speakingRate))
    $stream = Await-WinRt ($synth.SynthesizeTextToStreamAsync($text)) ([Windows.Media.SpeechSynthesis.SpeechSynthesisStream])
    $reader = [Windows.Storage.Streams.DataReader]::new($stream)
    $null = Await-WinRt ($reader.LoadAsync([uint32]$stream.Size)) ([uint32])
    $buffer = New-Object byte[] ([int]$stream.Size)
    $reader.ReadBytes($buffer)
    [IO.File]::WriteAllBytes($OutPath, $buffer)
    @{
        ok = $true
        voice = $selected.DisplayName
        engine = "winrt"
    } | ConvertTo-Json -Compress
    exit 0
}
catch {
}

try {
    Add-Type -AssemblyName System.Speech
    $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
    $voices = $synth.GetInstalledVoices() | ForEach-Object { $_.VoiceInfo.Name }
    $selected = $Voice
    if ($voices -notcontains $selected) {
        $selected = $synth.GetInstalledVoices() |
            Where-Object { $_.VoiceInfo.Culture.Name -eq "zh-CN" } |
            Select-Object -First 1 -ExpandProperty VoiceInfo |
            Select-Object -ExpandProperty Name
    }
    if ($selected) {
        $synth.SelectVoice($selected)
    }
    $synth.Rate = [Math]::Max(-10, [Math]::Min(10, $Rate))
    $synth.Volume = 100
    $synth.SetOutputToWaveFile($OutPath)
    $synth.Speak($text)
    $synth.Dispose()
    @{
        ok = $true
        voice = $selected
        engine = "sapi"
    } | ConvertTo-Json -Compress
}
catch {
    @{
        ok = $false
        error = $_.Exception.Message
    } | ConvertTo-Json -Compress
    exit 1
}
