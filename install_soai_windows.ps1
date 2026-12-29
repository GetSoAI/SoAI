$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 3.0
$script:SoAIInstallerPath = $PSCommandPath

function Write-SoAIStatus {
    param([Parameter(Mandatory = $true)][string]$Message)
    Write-Host ">>> $Message"
}

function Get-SoAILocalPayloadRoot {
    $scriptPath = $script:SoAIInstallerPath
    if ([string]::IsNullOrWhiteSpace($scriptPath)) {
        return $null
    }
    $scriptItem = Get-Item -LiteralPath $scriptPath -ErrorAction SilentlyContinue
    if ($null -eq $scriptItem -or $scriptItem.PSIsContainer) {
        return $null
    }
    $sourceRoot = $scriptItem.Directory.FullName
    $localInstaller = 'install_soai_from_release.bat'
    if ([IO.File]::Exists((Join-Path $sourceRoot 'backend\core\bootstrap\filename_digests.json')) -and [IO.File]::Exists((Join-Path $sourceRoot 'install-soai-from-release.bat'))) {
        $localInstaller = 'install-soai-from-release.bat'
    }
    $requiredFiles = @(
        'VERSION',
        'backend\main.py',
        'frontend\index.html',
        'plugins\ollama.soaiplugin',
        $localInstaller,
        'soai.exe'
    )
    foreach ($relativePath in $requiredFiles) {
        $candidate = Join-Path $sourceRoot $relativePath
        if (!(Test-Path -LiteralPath $candidate -PathType Leaf)) {
            return $null
        }
    }
    return $sourceRoot
}

function Test-SoAIAdministrator {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = [Security.Principal.WindowsPrincipal]::new($identity)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Invoke-SoAILocalInstall {
    param([Parameter(Mandatory = $true)][string]$SourceRoot)
    $launcherPath = Join-Path $SourceRoot 'soai.exe'
    Write-SoAIStatus 'Complete local SoAI payload detected; release download will be skipped.'
    $startParameters = @{
        FilePath = $launcherPath
        ArgumentList = 'install'
        Wait = $true
        PassThru = $true
    }
    if (Test-SoAIAdministrator) {
        $startParameters.NoNewWindow = $true
    } else {
        Write-SoAIStatus 'Administrator privileges are required to install SoAI.'
        $startParameters.Verb = 'RunAs'
    }
    $process = Start-Process @startParameters
    try {
        if ($process.ExitCode -ne 0) {
            throw "Local SoAI installer failed with exit code $($process.ExitCode)."
        }
    } finally {
        $process.Dispose()
    }
}

function Get-SoAIReleaseAsset {
    param(
        [Parameter(Mandatory = $true)][object[]]$Assets,
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$Tag,
        [Parameter(Mandatory = $true)][long]$MaximumBytes
    )
    $matches = @($Assets | Where-Object { $_.name -eq $Name })
    if ($matches.Count -ne 1) {
        throw "Latest GitHub release must contain exactly one asset named $Name."
    }
    $asset = $matches[0]
    $expectedUrl = "https://github.com/GetSoAI/SoAI/releases/download/$Tag/$Name"
    if ($asset.browser_download_url -ne $expectedUrl) {
        throw "Latest GitHub release asset URL is invalid: $Name"
    }
    $size = 0L
    if (![long]::TryParse([string]$asset.size, [ref]$size) -or $size -le 0 -or $size -gt $MaximumBytes) {
        throw "Latest GitHub release asset size is invalid: $Name"
    }
    return [pscustomobject]@{
        Name = $Name
        Size = $size
        Url = $expectedUrl
    }
}

function Get-SoAIHttpRetryDecision {
    param(
        [Parameter(Mandatory=$true)][Exception]$Failure,
        [Parameter(Mandatory=$true)][int]$Attempt
    )
    $httpStatus = 0
    $networkStatus = ''
    $retryAfter = ''
    $retryable = $false
    $integrityFailure = $false
    $visited = New-Object 'System.Collections.Generic.HashSet[Exception]'
    for ($current = $Failure; $null -ne $current -and $visited.Add($current); $current = $current.InnerException) {
        if ($current -is [System.Security.Authentication.AuthenticationException]) {
            $retryable = $false
            $integrityFailure = $true
            break
        }
        if ($current -is [System.Net.WebException]) {
            $networkStatus = [string]$current.Status
            if ($current.Response -is [System.Net.HttpWebResponse]) {
                $httpStatus = [int]$current.Response.StatusCode
                $retryAfter = $current.Response.Headers['Retry-After']
            }
            $retryable = $networkStatus -in @(
                'Timeout', 'ConnectFailure', 'NameResolutionFailure', 'ProxyNameResolutionFailure',
                'ReceiveFailure', 'SendFailure', 'ConnectionClosed', 'KeepAliveFailure'
            )
            if ($networkStatus -in @('TrustFailure', 'SecureChannelFailure', 'RequestCanceled')) {
                $retryable = $false
                $integrityFailure = $true
                break
            }
        }
        elseif ($PSVersionTable.PSVersion.Major -ge 6 -and $current -is [Microsoft.PowerShell.Commands.HttpResponseException]) {
            $httpStatus = [int]$current.Response.StatusCode
            if ($null -ne $current.Response.Headers.RetryAfter) {
                $retryAfter = $current.Response.Headers.RetryAfter.ToString()
            }
        }
        elseif ($current -is [System.Net.Sockets.SocketException]) {
            $networkStatus = [string]$current.SocketErrorCode
            $retryable = $networkStatus -in @(
                'NetworkDown', 'NetworkUnreachable', 'ConnectionAborted', 'ConnectionReset',
                'HostDown', 'HostUnreachable', 'TimedOut', 'ConnectionRefused', 'HostNotFound',
                'TryAgain', 'NoData'
            )
        }
        elseif ($current -is [TimeoutException]) {
            $networkStatus = 'Timeout'
            $retryable = $true
        }
    }
    if ($httpStatus -ne 0 -and !$integrityFailure) {
        $retryable = $httpStatus -in @(408, 429, 500, 502, 503, 504)
    }
    $delay = -1.0
    if ($retryable -and $Attempt -lt 6) {
        $delay = [Math]::Min(30, [Math]::Pow(2, $Attempt))
        $seconds = 0.0
        $date = [DateTimeOffset]::MinValue
        if (![string]::IsNullOrWhiteSpace($retryAfter)) {
            if ([double]::TryParse($retryAfter, [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$seconds)) {
                if ([double]::IsNaN($seconds) -or $seconds -lt 0) {
                    $seconds = 0
                }
            }
            elseif ([DateTimeOffset]::TryParse($retryAfter, [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::AssumeUniversal, [ref]$date)) {
                $seconds = [Math]::Max(0, ($date - [DateTimeOffset]::UtcNow).TotalSeconds)
            }
            if ($seconds -gt 300) {
                $delay = -1
            }
            else {
                $delay = [Math]::Max($delay, $seconds)
            }
        }
    }
    return [pscustomobject]@{
        DelaySeconds = $delay
        HttpStatus = $httpStatus
        NetworkStatus = $networkStatus
        ExceptionType = $Failure.GetType().FullName
    }
}

function Invoke-SoAIHttpDownload {
    param(
        [Parameter(Mandatory=$true)][uri]$Uri,
        [Parameter(Mandatory=$true)][string]$Destination,
        [Parameter(Mandatory=$true)][int]$TimeoutSeconds,
        [Parameter(Mandatory=$true)][string]$DiagnosticDirectory,
        [hashtable]$Headers = @{}
    )
    if ($Uri.Scheme -ne 'https') {
        throw 'SoAI downloads require HTTPS.'
    }
    New-Item -ItemType Directory -Force -Path $DiagnosticDirectory | Out-Null
    $operation = [Guid]::NewGuid().ToString('N')
    $safeUri = [UriBuilder]::new($Uri)
    $safeUri.UserName = ''
    $safeUri.Password = ''
    $safeUri.Query = ''
    $safeUri.Fragment = ''
    for ($attempt = 1; $attempt -le 6; $attempt += 1) {
        $evidencePath = Join-Path $DiagnosticDirectory "download-$operation.attempt-$attempt.json"
        $evidence = [ordered]@{
            command = 'Invoke-WebRequest'
            uri = $safeUri.Uri.AbsoluteUri
            attempt = $attempt
            timeout_seconds = $TimeoutSeconds
            started_at_utc = [DateTimeOffset]::UtcNow.ToString('o')
            outcome = 'started'
        }
        $evidence | ConvertTo-Json | Set-Content -LiteralPath $evidencePath -Encoding UTF8 -ErrorAction Stop
        if (Test-Path -LiteralPath $Destination) {
            Remove-Item -LiteralPath $Destination -Force -ErrorAction Stop
        }
        try {
            Invoke-WebRequest -Uri $Uri -OutFile $Destination -Headers $Headers -UseBasicParsing `
                -MaximumRedirection 20 -TimeoutSec $TimeoutSeconds -ErrorAction Stop
        }
        catch {
            $decision = Get-SoAIHttpRetryDecision -Failure $_.Exception -Attempt $attempt
            $evidence['outcome'] = 'failed'
            $evidence['http_status'] = $decision.HttpStatus
            $evidence['network_status'] = $decision.NetworkStatus
            $evidence['exception_type'] = $decision.ExceptionType
            $evidence['retry_delay_seconds'] = $decision.DelaySeconds
            $evidence | ConvertTo-Json | Set-Content -LiteralPath $evidencePath -Encoding UTF8 -ErrorAction Stop
            Write-Warning "Download attempt $attempt/6 failed. Diagnostics: $evidencePath"
            if ($decision.DelaySeconds -lt 0) {
                throw
            }
            Start-Sleep -Milliseconds ([int][Math]::Ceiling($decision.DelaySeconds * 1000))
            continue
        }
        $evidence['outcome'] = 'downloaded'
        $evidence | ConvertTo-Json | Set-Content -LiteralPath $evidencePath -Encoding UTF8 -ErrorAction Stop
        return
    }
}

function Save-SoAIReleaseAsset {
    param(
        [Parameter(Mandatory = $true)][object]$Asset,
        [Parameter(Mandatory = $true)][string]$Destination,
        [Parameter(Mandatory = $true)][string]$DiagnosticDirectory
    )
    Invoke-SoAIHttpDownload -Uri $Asset.Url -Destination $Destination -TimeoutSeconds 7200 -DiagnosticDirectory $DiagnosticDirectory
    $download = Get-Item -LiteralPath $Destination
    if ($download.Length -ne $Asset.Size) {
        throw "Downloaded release asset size is invalid: $($Asset.Name)"
    }
}

function Get-SoAIInstallDirectory {
    $machine = [Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine', 'Registry64')
    try {
        $product = $machine.OpenSubKey('Software\SoAI')
        if ($null -ne $product) {
            try {
                $directory = $product.GetValue('InstallDir')
                if ($null -ne $directory) {
                    if ($directory -isnot [string] -or $directory -notmatch '^[A-Za-z]:\\') {
                        throw 'Check the registered SoAI installation directory before retrying.'
                    }
                    return $directory
                }
            } finally { $product.Dispose() }
        }
    } finally { $machine.Dispose() }
    return Join-Path $env:ProgramW6432 'SoAI'
}

function Get-SoAIInstalledVersion {
    param([Parameter(Mandatory=$true)][string]$Directory)
    if (!(Test-Path -LiteralPath $Directory)) { return }
    $root = Get-Item -LiteralPath $Directory -Force
    if (!$root.PSIsContainer -or ($root.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Check the SoAI installation directory before retrying.'
    }
    $path = Join-Path $Directory 'VERSION'
    $retained = $false
    if (!(Test-Path -LiteralPath $path)) {
        if ((Test-Path -LiteralPath (Join-Path $Directory 'backend\main.py')) -or
            (Test-Path -LiteralPath (Join-Path $Directory '.soai_install_manifest.json'))) {
            throw 'The installed SoAI VERSION file is missing. Repair it before retrying.'
        }
        $path = Join-Path $Directory '.soai-install-root'
        if (!(Test-Path -LiteralPath $path)) {
            if (Test-Path -LiteralPath (Join-Path $Directory 'data')) {
                throw 'Restore the versioned SoAI installation marker before reusing retained data.'
            }
            return
        }
        $retained = $true
    }
    $file = Get-Item -LiteralPath $path -Force
    if ($file.PSIsContainer -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $file.Length -gt 128) {
        throw 'Check the installed SoAI VERSION file before retrying.'
    }
    $stream = $file.OpenRead()
    try {
        $bytes = New-Object byte[] 129
        $count = $stream.Read($bytes, 0, $bytes.Length)
        if ($count -gt 128 -or $stream.Length -ne $count) { throw 'Cannot verify the installed SoAI version.' }
        $contents = [Text.Encoding]::ASCII.GetString($bytes, 0, $count)
    } finally { $stream.Dispose() }
    if ($retained) {
        if ($contents -cnotmatch '\ASoAI Windows Installer Root\r\nVersion=([0-9.]+)(?:\r\n)?\z') {
            throw 'Restore the versioned SoAI installation marker before reusing retained data.'
        }
        $version = $Matches[1]
    } else {
        $version = $contents.TrimEnd([char[]](13,10))
    }
    if ($version.Length -gt 64 -or $version -cnotmatch '\A[1-9][0-9]*\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\z') {
        throw 'Invalid installed SoAI version. Check VERSION before retrying.'
    }
    return $version
}

function Get-SoAIReleaseUri {
    param([string]$InstalledVersion)
    $latest = 'https://api.github.com/repos/GetSoAI/SoAI/releases/latest'
    if (!$InstalledVersion) { return $latest }
    $request = [Net.HttpWebRequest]::Create('https://soai.to/update/latest')
    $request.Method = 'HEAD'
    $request.AllowAutoRedirect = $false
    $request.Timeout = 30000
    $request.UserAgent = 'SoAI-Installer/1'
    $request.Headers['X-SoAI-Version'] = $InstalledVersion
    $response = $request.GetResponse()
    try {
        $locations = $response.Headers.GetValues('Location')
        if ([int]$response.StatusCode -ne 302 -or $null -eq $locations -or $locations.Length -ne 1) {
            throw 'Expected a single release redirect from soai.to.'
        }
        $location = $locations[0]
        if ($location -cnotmatch '\Ahttps://api\.github\.com/repos/GetSoAI/SoAI/releases/tags/v[1-9][0-9]*\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\z') {
            throw 'Invalid release redirect from soai.to.'
        }
        return $location
    } finally { $response.Dispose() }
}

function Assert-SoAIUpgradeVersion {
    param([string]$InstalledVersion, [string]$CandidateVersion)
    $installed = [version]$InstalledVersion
    $candidate = [version]$CandidateVersion
    if ($installed -lt [version]'1.1.0') { throw 'Install SoAI 1.1.0 first, then retry.' }
    if ($candidate -lt $installed) { throw 'The published SoAI release is older than the installed version.' }
    $bridge = "$($installed.Major + 1).0.0"
    if ($candidate.Major -gt $installed.Major -and $CandidateVersion -cne $bridge) {
        throw "Install SoAI $bridge first, then retry. Keep the existing data."
    }
}

function Invoke-SoAINetworkInstall {
    [Net.ServicePointManager]::SecurityProtocol = `
        [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    Write-SoAIStatus 'Resolving the compatible SoAI release from GitHub...'
    $installedVersion = Get-SoAIInstalledVersion -Directory (Get-SoAIInstallDirectory)
    $releaseUri = Get-SoAIReleaseUri -InstalledVersion $installedVersion
    $headers = @{
        Accept = 'application/vnd.github+json'
        'User-Agent' = 'SoAI-Installer/1'
        'X-GitHub-Api-Version' = '2022-11-28'
    }
    $diagnosticDirectory = Join-Path ([IO.Path]::GetTempPath()) ("soai-install-diagnostics-" + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $diagnosticDirectory | Out-Null
    Write-SoAIStatus "Installer diagnostics: $diagnosticDirectory"
    $releasePath = Join-Path $diagnosticDirectory 'release.json'
    Invoke-SoAIHttpDownload -Uri $releaseUri `
        -Headers $headers -Destination $releasePath -TimeoutSeconds 120 -DiagnosticDirectory $diagnosticDirectory
    if ((Get-Item -LiteralPath $releasePath).Length -gt 8388608) {
        throw 'Latest GitHub release metadata exceeds its size limit.'
    }
    $release = [IO.File]::ReadAllText($releasePath) | ConvertFrom-Json
    if ($release.draft -ne $false -or $release.prerelease -ne $false) {
        throw 'Latest GitHub release is not a published stable release.'
    }
    $tag = [string]$release.tag_name
    if ($tag -notmatch '^v[0-9]+\.[0-9]+\.[0-9]+$') {
        throw 'Latest GitHub release tag is invalid.'
    }
    $version = $tag.Substring(1)
    if ($releaseUri.Contains('/tags/') -and !$releaseUri.EndsWith('/tags/' + $tag, [StringComparison]::Ordinal)) {
        throw 'GitHub release does not match the selected version.'
    }
    if ($installedVersion) {
        Assert-SoAIUpgradeVersion -InstalledVersion $installedVersion -CandidateVersion $version
    }
    $setupName = "SoAI-$version-windows-x64-setup.exe"
    $checksumName = "$setupName.sha256"
    $assets = @($release.assets)
    $schema = if ([version]$version -gt [version]'2.0.0') { 2 } else { 1 }
    $manifestName = "SoAI-$version-release-manifest-v$schema.json"
    $manifestAsset = Get-SoAIReleaseAsset -Assets $assets -Name $manifestName -Tag $tag -MaximumBytes 67108864
    $signatureAsset = Get-SoAIReleaseAsset -Assets $assets -Name "$manifestName.sig" -Tag $tag -MaximumBytes 8192
    $setupAsset = Get-SoAIReleaseAsset `
        -Assets $assets `
        -Name $setupName `
        -Tag $tag `
        -MaximumBytes 2147483648
    $checksumAsset = Get-SoAIReleaseAsset `
        -Assets $assets `
        -Name $checksumName `
        -Tag $tag `
        -MaximumBytes 1024
    $temporaryRoot = Join-Path ([IO.Path]::GetTempPath()) ("soai-install-" + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $temporaryRoot | Out-Null
    $installSucceeded = $false
    try {
        $setupPath = Join-Path $temporaryRoot $setupName
        $checksumPath = Join-Path $temporaryRoot $checksumName
        Write-SoAIStatus "Downloading SoAI $version for Windows..."
        Save-SoAIReleaseAsset -Asset $checksumAsset -Destination $checksumPath -DiagnosticDirectory $diagnosticDirectory
        Save-SoAIReleaseAsset -Asset $setupAsset -Destination $setupPath -DiagnosticDirectory $diagnosticDirectory
        $checksumText = [IO.File]::ReadAllText($checksumPath)
        $escapedSetupName = [Regex]::Escape($setupName)
        if ($checksumText -notmatch "^([0-9a-f]{64})  $escapedSetupName`r?`n?$") {
            throw 'SoAI Windows installer checksum sidecar is invalid.'
        }
        $expectedHash = $Matches[1]
        $actualHash = (Get-FileHash -LiteralPath $setupPath -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($actualHash -ne $expectedHash) {
            throw 'SoAI Windows installer checksum verification failed.'
        }
        $manifestPath = Join-Path $temporaryRoot $manifestName
        $signaturePath = "$manifestPath.sig"
        Save-SoAIReleaseAsset -Asset $manifestAsset -Destination $manifestPath -DiagnosticDirectory $diagnosticDirectory
        Save-SoAIReleaseAsset -Asset $signatureAsset -Destination $signaturePath -DiagnosticDirectory $diagnosticDirectory
        $node = Join-Path $temporaryRoot 'node.exe'
        Invoke-SoAIHttpDownload -Uri 'https://nodejs.org/dist/v24.22.1/win-x64/node.exe' -Destination $node -TimeoutSeconds 300 -DiagnosticDirectory $diagnosticDirectory
        if ((Get-FileHash -LiteralPath $node -Algorithm SHA256).Hash -ne 'd702daa815eabbff763c7d3808e235cf031cf2ca70211b56847bc72f51e240e5') {
            throw 'The downloaded Node.js release verifier did not match its pinned hash.'
        }
        $verifier = Join-Path $temporaryRoot 'verify.cjs'
        $program = @'
const fs = require('node:fs');
const crypto = require('node:crypto');
const [version, manifestPath, signaturePath, name, size, hash] = process.argv.slice(2);
const parts = version.split('.').map(Number);
if (parts.length !== 3 || !parts.every(Number.isSafeInteger)) throw Error('Invalid release version.');
const modern = parts[0] > 2 || (parts[0] === 2 && (parts[1] > 0 || parts[2] > 0));
const raw = Buffer.from(modern ? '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' : 'CGaMOT/YiAPhi/5WKUJuLlwOeQ50JI/ibWmduxiHzNI=', 'base64');
const header = Buffer.from(modern ? '30820a32300b060960864801650304031303820a2100' : '302a300506032b6570032100', 'hex');
const key = crypto.createPublicKey({key: Buffer.concat([header, raw]), type: 'spki', format: 'der'});
const bytes = fs.readFileSync(manifestPath);
const encoded = fs.readFileSync(signaturePath, 'utf8').trim();
const signature = Buffer.from(encoded, 'base64');
if (signature.toString('base64') !== encoded || signature.length !== (modern ? 4627 : 64) ||
    !crypto.verify(null, bytes, key, signature)) throw Error('Invalid SoAI release signature.');
const manifest = JSON.parse(bytes.toString('utf8'));
if (manifest.schema_version !== (modern ? 2 : 1) || manifest.product !== 'SoAI' ||
    manifest.signature_algorithm !== (modern ? 'ml-dsa-87' : 'ed25519') ||
    manifest.edition !== 'soai-core' || manifest.version !== version || manifest.core_version !== version ||
    manifest.release_identity.immutable_tag !== 'v' + version ||
    manifest.public_trust.release_signing_key_sha256 !== crypto.createHash('sha256').update(raw).digest('hex'))
    throw Error('Invalid signed SoAI release identity.');
const installer = name.endsWith('.exe');
const records = installer ? manifest.installers : manifest.update_archives;
const matches = records.filter(record => record.name === name);
if (matches.length !== 1 || matches[0].type !== (installer ? 'installer' : 'complete_archive') ||
    matches[0].size_bytes !== Number(size) || matches[0].sha256 !== hash)
    throw Error('SoAI download does not match the signed release.');
'@
        [IO.File]::WriteAllText($verifier, $program)
        $savedOptions = $env:NODE_OPTIONS
        try {
            $env:NODE_OPTIONS = $null
            & $node $verifier $version $manifestPath $signaturePath $setupName $setupAsset.Size $actualHash
            if ($LASTEXITCODE -ne 0) { throw 'SoAI Windows installer signature verification failed.' }
        } finally {
            $env:NODE_OPTIONS = $savedOptions
        }
        Write-SoAIStatus 'Starting the signature-verified SoAI Windows installer...'
        $process = Start-Process -FilePath $setupPath -Wait -PassThru
        if ($process.ExitCode -ne 0) {
            throw "SoAI Windows installer failed with exit code $($process.ExitCode)."
        }
        $installSucceeded = $true
    } catch {
        Write-Warning "Installer diagnostics: $diagnosticDirectory"
        throw
    } finally {
        if (Test-Path -LiteralPath $temporaryRoot) {
            try {
                Remove-Item -LiteralPath $temporaryRoot -Recurse -Force
            } catch {
                if ($installSucceeded) {
                    throw
                }
                Write-Warning "Failed to remove temporary installer directory: $temporaryRoot"
            }
        }
    }
}

if ($env:OS -ne 'Windows_NT') {
    throw 'This installer supports Windows only.'
}
if (![Environment]::Is64BitOperatingSystem -or [Environment]::OSVersion.Version.Major -lt 10) {
    throw 'SoAI requires 64-bit Windows 10 or later.'
}
$localPayloadRoot = Get-SoAILocalPayloadRoot
if ($null -ne $localPayloadRoot) {
    Invoke-SoAILocalInstall -SourceRoot $localPayloadRoot
    Write-SoAIStatus 'Local SoAI installation completed successfully.'
} else {
    Invoke-SoAINetworkInstall
    Write-SoAIStatus 'SoAI installation completed successfully.'
}
