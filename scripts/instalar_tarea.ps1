#requires -Version 5.1
<#
Registra la sincronización de RUN para la sesión del usuario actual.
Ejemplo: .\scripts\instalar_tarea.ps1 -CarpetaLocal 'G:\Mi unidad\Trozado'
Eliminar: .\scripts\instalar_tarea.ps1 -Desinstalar
#>
[CmdletBinding(DefaultParameterSetName = 'Instalar')]
param(
    [Parameter(Mandatory = $true, ParameterSetName = 'Instalar')]
    [string]$CarpetaLocal,

    [Parameter(ParameterSetName = 'Instalar')]
    [string]$Python,

    # Subcarpetas de primer nivel a recorrer; '' para recorrer todas.
    [Parameter(ParameterSetName = 'Instalar')]
    [string]$Incluir = 'Run *',

    [Parameter(Mandatory = $true, ParameterSetName = 'Desinstalar')]
    [switch]$Desinstalar
)

$ErrorActionPreference = 'Stop'
$nombreTarea = 'Indicadores Trozado - Sincronizar RUN'

if ($Desinstalar) {
    $existente = Get-ScheduledTask -TaskName $nombreTarea -ErrorAction SilentlyContinue
    if ($existente) {
        Unregister-ScheduledTask -TaskName $nombreTarea -Confirm:$false
    }
    Write-Host "Estado de la tarea '$nombreTarea': desinstalada."
    return
}

$raizRepo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
if (-not (Test-Path -LiteralPath $CarpetaLocal -PathType Container)) {
    throw 'La carpeta local no existe o no es accesible. Revise Google Drive para escritorio.'
}
$rutaLocal = (Resolve-Path -LiteralPath $CarpetaLocal).ProviderPath

if (-not $Python) {
    $Python = (Get-Command python.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
}
$rutaPython = (Get-Command $Python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
if ([System.IO.Path]::GetFileName($rutaPython) -ine 'pythonw.exe') {
    $rutaPython = Join-Path (Split-Path -Parent $rutaPython) 'pythonw.exe'
}
if (-not (Test-Path -LiteralPath $rutaPython -PathType Leaf)) {
    throw 'No se encontró pythonw.exe junto a python.exe. Indique su ruta con -Python.'
}

$scriptSync = Join-Path $raizRepo 'scripts\sync_drive.py'
# El punto final evita que una barra final de la carpeta escape la comilla de cierre.
$rutaLocal = Join-Path $rutaLocal '.'
$argumentos = '"{0}" --carpeta-local "{1}"' -f $scriptSync, $rutaLocal
if ($Incluir) {
    $argumentos += ' --incluir "{0}"' -f $Incluir
}
$accion = New-ScheduledTaskAction -Execute $rutaPython -Argument $argumentos -WorkingDirectory $raizRepo
$usuario = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $usuario -LogonType Interactive -RunLevel Limited

# Sin RepetitionDuration ni EndBoundary: repetición indefinida.
$ahora = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 15)
$inicioSesion = New-ScheduledTaskTrigger -AtLogOn -User $usuario
$inicioSesion.Repetition = $ahora.Repetition
$opciones = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask -TaskName $nombreTarea -Action $accion -Trigger @($ahora, $inicioSesion) `
    -Principal $principal -Settings $opciones -Force `
    -Description 'Carga RUN desde Drive para escritorio cada 15 minutos, solo con la sesión del usuario iniciada.' | Out-Null

Get-ScheduledTask -TaskName $nombreTarea | ForEach-Object {
    Write-Host ("Tarea: {0} | Estado: {1} | Usuario: {2}" -f $_.TaskName, $_.State, $usuario)
}
Get-ScheduledTaskInfo -TaskName $nombreTarea | ForEach-Object {
    Write-Host ("Próxima ejecución: {0} | Último resultado: {1}" -f $_.NextRunTime, $_.LastTaskResult)
}
