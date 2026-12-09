# Build dan push image ke registry (Windows PowerShell).
# Contoh: .\deploy\build-push.ps1 -Registry registry.domainanda.com -Tag 1.0.0
param(
  [Parameter(Mandatory = $true)][string]$Registry,   # mis. registry.domainanda.com, docker.io/namaakun, ghcr.io/namaakun
  [string]$Tag = (Get-Date -Format "yyyy.MM.dd-HHmm"),
  [string]$Name = "bsb-route-optimizer"
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$img = "$Registry/$Name"
docker build --platform linux/amd64 -t "${img}:$Tag" -t "${img}:latest" .
if ($LASTEXITCODE -ne 0) { throw "Build gagal" }
docker push "${img}:$Tag"
docker push "${img}:latest"
Write-Host "Selesai. Pakai IMAGE=${img}:$Tag di stack Portainer."
