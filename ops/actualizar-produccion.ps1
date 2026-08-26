#Requires -Version 5.0
<#
.SYNOPSIS
Actualiza el observatorio en la PC de producción de Windows.
Aborta en el primer error.
#>

param(
    # Permite correrlo fuera de `main`. Es deliberado y hay que escribirlo.
    [switch]$Forzar
)

$ErrorActionPreference = 'Stop'
$repo = 'C:\observatorio\observatorio-riesgo-vial'
$node20 = 'C:\observatorio\tools\node20\node.exe'

function Write-Header {
    param([string]$text)
    Write-Host "`n=== $text ===" -ForegroundColor Cyan
}

function Write-Success {
    param([string]$text)
    Write-Host $text -ForegroundColor Green
}

function Write-Error-Custom {
    param([string]$text)
    Write-Host $text -ForegroundColor Red
    exit 1
}

try {
    Set-Location $repo

    # 1. Verificar cambios locales sin commitear
    Write-Header 'Verificando cambios locales'
    $status = & git status --porcelain
    if ($status) {
        Write-Warning 'Hay cambios locales sin commitear:'
        Write-Host $status
        Write-Warning 'No se pisarán. Commitea o haz stash antes de reintentar.'
        exit 1
    }
    Write-Success 'Sin cambios locales'

    # 1bis. Este script actualiza PRODUCCION, y produccion vive en `main`.
    #
    # Reconstruye la web y reinicia los servicios: correrlo sobre una rama de
    # desarrollo publica trabajo sin probar en la maquina que sirve el sistema.
    # Para desarrollar contra los datos vivos SIN tocar produccion, cloná la rama
    # en otro directorio (por ejemplo C:\observatorio\dev): apunta a la misma
    # base, asi que se trabaja con datos reales y este directorio queda intacto.
    Write-Header 'Verificando la rama'
    $rama = (& git rev-parse --abbrev-ref HEAD).Trim()
    if ($rama -ne 'main' -and -not $Forzar) {
        Write-Error-Custom @"
Estas en la rama '$rama' y este script solo actualiza produccion desde 'main'.
Si de verdad querias esto, volvé a correrlo con -Forzar.
Si querias desarrollar con datos vivos sin tocar produccion:
  git clone -b $rama https://github.com/xbachi/observatorio-riesgo-vial.git C:\observatorio\dev
"@
    }
    Write-Success "Rama: $rama"

    # 2. Git pull
    Write-Header 'Descargando cambios (git pull)'
    & git pull
    if ($LASTEXITCODE -ne 0) {
        Write-Error-Custom 'git pull falló'
    }
    Write-Success 'git pull OK'

    # 3. uv sync en ingest/
    Write-Header 'Actualizando dependencias (uv sync)'
    Set-Location "$repo\ingest"
    & uv sync
    if ($LASTEXITCODE -ne 0) {
        Write-Error-Custom 'uv sync falló'
    }
    Write-Success 'uv sync OK'

    # 4. Migraciones de BD
    Write-Header 'Ejecutando migraciones (cli.py db migrate)'
    & uv run cli.py db migrate
    if ($LASTEXITCODE -ne 0) {
        Write-Error-Custom 'cli.py db migrate falló'
    }

    # Verificar que no quedo NINGUNA pendiente.
    #
    # `db migrate` no tiene flag de estado --- se comprobo: `--status` no existe y
    # el comando aborta con "unrecognized arguments". Lo que si hace es ser
    # IDEMPOTENTE: correrlo de nuevo sobre una base al dia imprime exactamente
    # "sin migraciones pendientes". Esa es la verificacion.
    $salida = & uv run cli.py db migrate 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0) {
        Write-Error-Custom "La verificacion de migraciones fallo: $salida"
    }
    if ($salida -notmatch 'sin migraciones pendientes') {
        Write-Error-Custom "Quedaron migraciones sin aplicar. Salida: $salida"
    }
    Write-Success 'Migraciones OK (sin pendientes)'

    # 5. pnpm install y build en web/
    Write-Header 'Instalando y compilando web (pnpm)'
    Set-Location "$repo\web"

    # Usar Node 20 dedicado
    if (-not (Test-Path $node20)) {
        Write-Error-Custom "Node 20 no encontrado en $node20"
    }

    $env:PATH = "C:\observatorio\tools\node20;$env:PATH"
    & pnpm install
    if ($LASTEXITCODE -ne 0) {
        Write-Error-Custom 'pnpm install falló'
    }

    & pnpm build
    if ($LASTEXITCODE -ne 0) {
        Write-Error-Custom 'pnpm build falló'
    }
    Write-Success 'pnpm build OK'

    # 6. Reiniciar servicios NSSM
    Write-Header 'Reiniciando servicios'
    & nssm restart ObservatorioScheduler
    if ($LASTEXITCODE -ne 0) {
        Write-Error-Custom 'nssm restart ObservatorioScheduler falló'
    }
    Write-Success 'ObservatorioScheduler reiniciado'

    & nssm restart ObservatorioWeb
    if ($LASTEXITCODE -ne 0) {
        Write-Error-Custom 'nssm restart ObservatorioWeb falló'
    }
    Write-Success 'ObservatorioWeb reiniciado'

    # 7. Verificación final con curl
    Write-Header 'Verificando disponibilidad'
    Start-Sleep -Seconds 3  # Dar tiempo a los servicios para levantarse

    $loginCode = & curl.exe -s -o $null -w '%{http_code}' 'http://localhost:3100/login'
    if ($loginCode -ne '200') {
        Write-Error-Custom "/login respondió $loginCode (esperaba 200)"
    }
    Write-Success '/login OK (200)'

    $rootCode = & curl.exe -s -o $null -w '%{http_code}' 'http://localhost:3100/'
    if ($rootCode -ne '307') {
        Write-Error-Custom "/ respondió $rootCode (esperaba 307 redirect a login)"
    }
    Write-Success '/ OK (307 redirect)'

    Write-Host "`n" -ForegroundColor Green
    Write-Success '✓ Actualización completada exitosamente'
}
catch {
    Write-Error-Custom "Error inesperado: $_"
}
