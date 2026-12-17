$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1

function Await($operation, [Type]$resultType) {
    $task = $asTask.MakeGenericMethod($resultType).Invoke($null, @($operation))
    $task.GetAwaiter().GetResult()
}

[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$inputData = [Console]::In.ReadToEnd() | ConvertFrom-Json
$speaker = [Windows.Media.SpeechSynthesis.SpeechSynthesizer,Windows.Media.SpeechSynthesis,ContentType=WindowsRuntime]::new()
try {
    $voice = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object {
        $_.Language -eq 'zh-CN' -and $_.Gender.ToString() -eq $inputData.voice
    } | Select-Object -First 1
    if (-not $voice) { exit 1 }
    $speaker.Voice = $voice
    $speaker.Options.IncludeWordBoundaryMetadata = $true
    $stream = Await ($speaker.SynthesizeTextToStreamAsync($inputData.text)) ([Windows.Media.SpeechSynthesis.SpeechSynthesisStream,Windows.Media.SpeechSynthesis,ContentType=WindowsRuntime])
    $words = @(foreach ($track in $stream.TimedMetadataTracks) {
        foreach ($cue in $track.Cues) {
            [ordered]@{text=$cue.Text; startMs=[int]$cue.StartTime.TotalMilliseconds; durationMs=[int]$cue.Duration.TotalMilliseconds}
        }
    })
    $reader = [Windows.Storage.Streams.DataReader,Windows.Storage.Streams,ContentType=WindowsRuntime]::new($stream)
    $count = Await ($reader.LoadAsync($stream.Size)) ([uint32])
    $bytes = [byte[]]::new($count)
    $reader.ReadBytes($bytes)
    $result = @{words=$words; audio=[Convert]::ToBase64String($bytes)}
    [Console]::Write(($result | ConvertTo-Json -Depth 4 -Compress))
}
finally {
    if ($reader) { $reader.Dispose() }
    if ($stream) { $stream.Dispose() }
    $speaker.Dispose()
}
