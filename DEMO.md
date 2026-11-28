# Demo Mbah Sawah (60 detik, tanpa teks di layar)

Rekam layar terminal + browser, narasi Bahasa Indonesia.

1. (0–10 dtk) Buka https://mbah-sawah-b63og.sprites.app/ — tunjukkan JSON agent.
2. (10–30 dtk) POST /diagnose dari terminal:
   curl -X POST https://mbah-sawah-b63og.sprites.app/diagnose \
     -H 'Content-Type: application/json' \
     -d '{"gejala":"daun cabai keriting dan menguning","bedeng":"bedeng-2","tanaman":"cabai"}'
   Tunjukkan jawaban LLM (penyakit virus, yakin sedang, tindakan hari ini).
3. (30–45 dtk) GET /bedeng?id=bedeng-2 — tunjukkan Mbah ingat riwayat bedeng.
4. (45–60 dtk) GET /cuaca — rencana rawat 3 hari Purwokerto; tutup: "Mbah Sawah,
   paman tani di Sprite, ingat tiap bedeng. Tag @flydotio."

Posting: X / LinkedIn / Reddit, tag @flydotio, sertakan link repo
https://github.com/soshixos/mbah-sawah dan link demo.
Submit: https://docs.google.com/forms/d/e/1FAIpQLSfZ_xearoDOSRXI3VjAbM4BJlObUdxSFO0SDwyZ8G6M2lapRQ/viewform
Deadline: 30 Nov 2026 15:00 WIB.
