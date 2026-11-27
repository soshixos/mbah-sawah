# Mbah Sawah — Hacksgiving 2026 (Fly.io)

Personal agent di Sprite yang mendiagnosis tanaman, mengingat tiap bedeng,
dan menagih panen dengan bukti. Bahasa Indonesia, jawaban ringkas.

## Status (28 Nov 00:30 WIB)
- Kode lokal JALAN + dites: `GET /`, `/health`, `/cuaca`, `/bedeng`, `POST /diagnose`.
- Bug SQLite-locked diperbaiki; tanpa konektor, diagnose balas fallback sopan, 0 panggilan LLM terpakai.
- Model `:free` terverifikasi live 28 Nov: `nvidia/nemotron-3.5-super-vl:free` (vision),
  `recursive/flint-v1.0:free` (teks), `google/gemma-4-31b-it:free`, 10 model free total.
- BLOKIR: butuh Yuni signup Fly.io di browser (email + kode 6 digit) + pilih konsep.
  Tanpa kartu: $1/7 hari. Dengan kartu: $5/bulan + $30 kredit Sprite (jebakan auto-PAYG bila lewat $5).

## Deploy (setelah akun Fly.io ada)
```bash
curl https://sprites.dev/install.sh | bash
sprite login
sprite create mbah-sawah
sprite use mbah-sawah
# Dashboard: Connectors -> Managed OpenRouter (1 klik) + GitHub (OAuth)
# Access policy: Name Prefix = mbah-sawah
# Di dalam Sprite:
SPRITES_GATEWAY_URL=https://api.sprites.dev/v1/gateway/openrouter/<connection_id> python3 agent.py
sprite-env services create mbah-sawah --cmd python3 --args "agent.py" --http-port 8080
```

## Endpoint
- `GET /` — info agent
- `POST /diagnose {"gejala","bedeng","tanaman"}` — diagnosis + simpan riwayat bedeng
- `GET /bedeng?id=bedeng-2` — riwayat bedeng
- `GET /cuaca` — Purwokerto 3 hari (Open-Meteo, gratis; 28 Nov sempat 429 dari IP bersama — coba ulang)
- `GET /health` — panggilan LLM hari ini (budget 50/hari, cache per gejala)

## Submit (deadline 30 Nov 15:00 WIB)
Form: https://docs.google.com/forms/d/e/1FAIpQLSfZ_xearoDOSRXI3VjAbM4BJlObUdxSFO0SDwyZ8G6M2lapRQ/viewform
Butuh: link kode, link demo, link postingan X/Bluesky/LinkedIn/Reddit tag @flydotio.
Payout/KYC belum tercantum di halaman resmi — belum terverifikasi.
