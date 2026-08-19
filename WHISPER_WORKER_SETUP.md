# Temporary Windows Whisper worker

The web dashboard, FastAPI API, authentication, recording intake, PostgreSQL data,
queue, and grading remain on `.68`. The Windows container is stateless: it receives
one recording, returns transcription data, and removes its temporary audio copy.
The original recording and every durable status remain on `.68` until the grade and
report are committed successfully.

## 1. Windows prerequisites

Install Docker Desktop with the WSL 2 backend, a supported NVIDIA GPU driver, and
enable Docker Desktop GPU support. In PowerShell, verify both before starting:

```powershell
docker version
nvidia-smi
docker run --rm --gpus all nvidia/cuda:12.8.1-cudnn-runtime-ubuntu24.04 nvidia-smi
```

If `nvidia-smi` is unavailable, this PC cannot use the CUDA settings. For a deliberate
CPU fallback set `WHISPER_DEVICE=cpu` and `WHISPER_COMPUTE_TYPE=int8`; it will be slower
but keeps the same API and `.68` integration.

## 2. Configure and start the Windows service

Run these commands from the repository root in PowerShell:

```powershell
Set-Location .\whisper_service
Copy-Item .env.example .env
$secretBytes = New-Object byte[] 48
[Security.Cryptography.RandomNumberGenerator]::Fill($secretBytes)
$whisperSecret = [Convert]::ToBase64String($secretBytes)
(Get-Content .env) -replace '^WHISPER_API_KEY=.*$', "WHISPER_API_KEY=$whisperSecret" | Set-Content .env
docker compose -f compose.windows.yaml -f compose.gpu.yaml up -d --build
docker compose -f compose.windows.yaml -f compose.gpu.yaml ps
```

For the CPU fallback, omit `-f compose.gpu.yaml` in every command and change the two
device settings in `.env` as described above. This Windows PC currently reports only
Intel UHD Graphics 630, so it must use that CPU fallback unless an NVIDIA GPU is added.

The first startup downloads `small.en` into the named Docker volume and may take a
few minutes. Model, device, compute type, bind address, and port are all configurable
in `whisper_service/.env`; none is hardcoded in application code.

Verify locally without displaying the secret:

```powershell
$whisperSecret = ((Get-Content .env | Where-Object { $_ -like 'WHISPER_API_KEY=*' }) -split '=',2)[1]
Invoke-RestMethod http://127.0.0.1:8001/health -Headers @{ 'X-API-Key' = $whisperSecret }
docker compose -f compose.windows.yaml -f compose.gpu.yaml logs --tail 100 whisper
```

Find the Windows LAN address to use from `.68`:

```powershell
Get-NetIPAddress -AddressFamily IPv4 |
  Where-Object { $_.IPAddress -notmatch '^(127|169\.254)\.' } |
  Select-Object InterfaceAlias,IPAddress,PrefixLength
```

Use the physical Ethernet/Wi-Fi LAN address, not a WSL, Docker, VPN, or loopback
address. Reserve that address in DHCP if possible.

## 3. Restrict Windows Firewall

Run PowerShell as Administrator. This example allows only `.68` (`192.168.11.68`)
to reach TCP 8001 on Private networks:

```powershell
New-NetFirewallRule `
  -DisplayName 'AI QA Whisper from .68' `
  -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8001 `
  -RemoteAddress 192.168.11.68 -Profile Private
```

For a trusted internal subnet instead, replace the remote address with its CIDR,
for example `192.168.11.0/24`. Never create a router port-forward for 8001, never
allow `Any`, and keep the Windows network profile Private. The API key is still
required even on the trusted LAN.

To inspect or remove only this rule later:

```powershell
Get-NetFirewallRule -DisplayName 'AI QA Whisper from .68'
Remove-NetFirewallRule -DisplayName 'AI QA Whisper from .68'
```

## 4. Configure and start `.68`

Copy the same API key securely to `/home/jason/qa-report/.env.docker`, and set the
Windows LAN IP in `WHISPER_API_URL`. Do not commit either value.

```bash
cd /home/jason/qa-report
nano .env.docker
```

Required `.68` entries:

```dotenv
TRANSCRIPTION_PROVIDER=whisper_api
TRANSCRIPTION_MODEL=small.en
WHISPER_API_URL=http://WINDOWS-LAN-IP:8001
WHISPER_API_KEY=THE-SAME-RANDOM-SECRET
WHISPER_TIMEOUT=1800
WHISPER_RETRY_SECONDS=60
ENABLE_TRANSCRIPTION_FALLBACK=false
```

Test the private route directly from `.68`, then rebuild and start the application:

```bash
set -a
. ./.env.docker
set +a
curl --fail --silent --show-error \
  -H "X-API-Key: ${WHISPER_API_KEY}" \
  "${WHISPER_API_URL}/health"
docker compose up -d --build --force-recreate web worker vicidial-sync
docker compose ps
docker compose logs --tail=100 web worker
curl --fail http://127.0.0.1:8502/health
```

The FastAPI dashboard also exposes `GET /api/v1/whisper/health` to authenticated
application users. Do not put the Whisper API key in a browser or frontend code.

## 5. Offline and recovery behavior

If Windows is off, asleep, disconnected, unhealthy, or times out, `.68` returns the
recording to `queued` with `next_attempt_at` set. A transient outage does not consume
the job's attempt budget. Interrupted `transcribing` and `grading` leases are recovered
automatically. PostgreSQL owns the unique recording ID, checksum deduplication,
transcript, timestamps, confidence, report, and status transitions:

`discovered -> queued -> downloading -> transcribing -> grading -> completed`

Failures use `failed` and remain retryable up to the configured attempt limit. A row
becomes `completed` only after its report is committed. The original file on `.68`
is not removed by the worker.

## 6. Move to the physical GPU server later

Deploy this same `whisper_service` directory and `.env` on the new server, apply the
same network restriction, verify `/health`, then change only this `.68` entry and
recreate the worker:

```dotenv
WHISPER_API_URL=http://NEW-PHYSICAL-SERVER-IP:8001
```

```bash
docker compose up -d --force-recreate worker
```
