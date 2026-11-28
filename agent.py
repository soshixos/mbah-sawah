#!/usr/bin/env python3
"""Mbah Sawah — personal agent di Fly.io Sprite (Hacksgiving 2026).

Paman tani galak yang mendiagnosis tanaman, mengingat tiap bedeng,
dan menagih panen dengan bukti. Bahasa Indonesia, jawaban ringkas.

Connector: Managed OpenRouter via Sprites gateway (model :free, $0).
  Gateway: $SPRITES_GATEWAY_URL, misal
  https://api.sprites.dev/v1/gateway/openrouter/<connection_id>
  Tanpa gateway (lokal): set OPENROUTER_API_KEY, pakai api.openrouter.ai.
Memori: SQLite di disk Sprite (persisten) + opsional Pinecone.
Cuaca: Open-Meteo, API publik gratis, tanpa key.
Budget: maks 50 panggilan LLM/hari (limit OpenRouter free), cache per gejala.
Stdlib only — tanpa dependensi.
"""
import hashlib
import json
import os
import sqlite3
import urllib.request
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

DB = os.environ.get("MBAH_DB", "mbah-sawah.db")
MODEL = os.environ.get("MBAH_MODEL", "nvidia/nemotron-3.5-super-vl:free")
TEXT_MODEL = os.environ.get("MBAH_TEXT_MODEL", "recursive/flint-v1.0:free")
DAILY_BUDGET = int(os.environ.get("MBAH_DAILY_BUDGET", "50"))
GATEWAY = os.environ.get("SPRITES_GATEWAY_URL",
                         "https://api.sprites.dev/v1/gateway/openrouter/KKvo396VCmtc74u6cf-QAw/v1")
OPENROUTER_KEY = os.environ.get("OPENROUTER_API_KEY", "")

SYSTEM = ("Kamu Mbah Sawah, paman tani galak dari Purwokerto. Jawab Bahasa "
          "Indonesia, ringkas, maksimal 5 kalimat. Sebut: kemungkinan penyakit/"
          "hama, tingkat yakin (rendah/sedang/tinggi), dan 1 tindakan hari ini. "
          "Kalau tidak yakin, bilang tidak yakin. Jangan mengarang obat kimia.")

import threading
# RLock, bukan Lock: db() membuat skema di dalam lock, dan pemanggil (calls_today,
# diagnose) juga memegang lock saat memanggil db() — Lock biasa deadlock di sini.
DB_LOCK = threading.RLock()
_SCHEMA_DONE = False

def db():
    """Satu koneksi singkat per operasi, WAL + busy_timeout. Skema dibuat sekali."""
    global _SCHEMA_DONE
    c = sqlite3.connect(DB, timeout=10)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=10000")
    if not _SCHEMA_DONE:
        with DB_LOCK:
            c.execute("CREATE TABLE IF NOT EXISTS bedeng (id TEXT PRIMARY KEY, tanaman TEXT, riwayat TEXT)")
            c.execute("CREATE TABLE IF NOT EXISTS diagnosis (hash TEXT PRIMARY KEY, gejala TEXT, hasil TEXT, ts TEXT)")
            c.execute("CREATE TABLE IF NOT EXISTS calls (day TEXT PRIMARY KEY, n INTEGER)")
            c.commit()
            _SCHEMA_DONE = True
    return c

def calls_today():
    """Baca/buat counter hari ini, commit langsung, koneksi langsung ditutup."""
    with DB_LOCK:
        c = db()
        try:
            c.execute("INSERT OR IGNORE INTO calls VALUES (?,0)", (str(date.today()),))
            c.commit()
            return c.execute("SELECT n FROM calls WHERE day=?", (str(date.today()),)).fetchone()[0]
        finally:
            c.close()

def _bump_calls():
    with DB_LOCK:
        c = db()
        try:
            c.execute("UPDATE calls SET n=n+1 WHERE day=?", (str(date.today()),))
            c.commit()
        finally:
            c.close()

def llm(prompt, vision=False):
    """Satu panggilan LLM hemat. Gateway Sprite diutamakan, tanpa key di box.
    Koneksi DB TIDAK PERNAH ditahan selama panggilan jaringan (itu penyebab
    'database is locked' di deploy pertama)."""
    if calls_today() >= DAILY_BUDGET:
        return None, "budget-habis"
    model = MODEL if vision else TEXT_MODEL
    body = json.dumps({"model": model, "messages": [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": prompt}]}).encode()
    if GATEWAY:
        url, headers = GATEWAY + "/chat/completions", {"Content-Type": "application/json"}
    elif OPENROUTER_KEY:
        url = "https://openrouter.ai/api/v1/chat/completions"
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + OPENROUTER_KEY}
    else:
        return None, "tanpa-konektor"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            out = json.loads(r.read())["choices"][0]["message"]["content"]
    except Exception as e:
        return None, f"gagal: {e}"
    _bump_calls()
    return out, "ok"

def cuaca(lat="-7.42", lon="109.24"):
    """Purwokerto default. Open-Meteo, gratis, tanpa key."""
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
           "&daily=temperature_2m_max,precipitation_probability_max&forecast_days=3&timezone=Asia%2FJakarta")
    try:
        with urllib.request.urlopen(url, timeout=15) as r:
            d = json.loads(r.read())["daily"]
        return [{"tanggal": t, "suhu_max": s, "hujan_%": h}
                for t, s, h in zip(d["time"], d["temperature_2m_max"], d["precipitation_probability_max"])]
    except Exception as e:
        return {"gagal": str(e)}

def diagnose(gejala, bedeng="bedeng-1", tanaman=""):
    h = hashlib.sha256(gejala.encode()).hexdigest()[:16]
    with DB_LOCK:
        c = db()
        try:
            row = c.execute("SELECT hasil FROM diagnosis WHERE hash=?", (h,)).fetchone()
        finally:
            c.close()
    if row:
        return {"hasil": row[0], "sumber": "cache", "bedeng": bedeng}
    hasil, status = llm(f"Tanaman: {tanaman or 'tidak disebut'}. Gejala: {gejala}. Diagnosis?", vision=False)
    if hasil is None:
        return {"hasil": f"Mbah gagal memanggil model ({status}). Coba lagi sebentar lagi.", "sumber": status, "bedeng": bedeng}
    with DB_LOCK:
        c = db()
        try:
            c.execute("INSERT OR REPLACE INTO diagnosis VALUES (?,?,?,date('now'))", (h, gejala, hasil))
            old = c.execute("SELECT riwayat FROM bedeng WHERE id=?", (bedeng,)).fetchone()
            riwayat = (old[0] + "\n" if old else "") + f"{date.today()}: {gejala} -> {hasil[:120]}"
            c.execute("INSERT OR REPLACE INTO bedeng VALUES (?,?,?)", (bedeng, tanaman, riwayat))
            c.commit()
        finally:
            c.close()
    return {"hasil": hasil, "sumber": "llm:" + MODEL, "bedeng": bedeng}

HTML_PAGE = """<!DOCTYPE html><html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="Mbah Sawah: paman tani di Fly.io Sprite. Diagnosis tanaman Bahasa Indonesia, ingat tiap bedeng.">
<meta property="og:title" content="Mbah Sawah — Paman Tani di Sprite">
<meta property="og:description" content="Diagnosis tanaman Bahasa Indonesia, ingat tiap bedeng.">
<title>Mbah Sawah — Paman Tani di Sprite</title>
<style>
:root{--paper:#f7f4ec;--ink:#1e2b1a;--muted:#5c6b54;--leaf:#2e7d32;--leaf-dark:#1f5c22;--terra:#c05621;--line:#d8d2bd;--card:#fffdf7;--serif:Georgia,'Times New Roman',serif;--sans:system-ui,-apple-system,'Segoe UI',sans-serif}
*{box-sizing:border-box}html,body{overflow-x:clip}body{margin:0;background:var(--paper);color:var(--ink);font-family:var(--sans);font-size:17px;line-height:1.55}
.wrap{max-width:680px;margin:0 auto;padding:20px 18px 48px}
header{display:flex;align-items:center;gap:12px;padding:6px 0 18px;border-bottom:2px solid var(--ink)}
.brand{font-family:var(--serif);font-size:22px;font-weight:700}
.badge{margin-left:auto;font-size:13px;color:var(--terra);border:1px solid var(--terra);border-radius:999px;padding:4px 10px;white-space:nowrap}
h1{font-family:var(--serif);font-size:40px;line-height:1.08;margin:26px 0 10px}
.lede{font-size:19px;color:var(--muted);margin:0 0 22px;max-width:34ch}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px}
label{display:block;margin:14px 0 5px;font-weight:600}
label:first-child{margin-top:0}
input,textarea{width:100%;padding:11px 12px;border:1px solid var(--line);border-radius:9px;font:inherit;background:#fff;color:var(--ink)}
input:focus-visible,textarea:focus-visible,button:focus-visible,a:focus-visible{outline:3px solid var(--terra);outline-offset:2px}
button{font:inherit;cursor:pointer;border-radius:9px}
.primary{display:block;width:100%;margin-top:18px;padding:14px;background:var(--leaf);color:#fff;border:0;font-weight:700;font-size:18px}
.primary:hover{background:var(--leaf-dark)}
.primary:disabled{opacity:.55}
.chip{margin:6px 6px 0 0;padding:7px 12px;background:var(--paper);color:var(--leaf-dark);border:1px solid var(--line);font-size:14px}
.chip:hover{border-color:var(--leaf)}
#hasil{white-space:pre-wrap;background:var(--card);border:1px solid var(--line);border-left:5px solid var(--terra);border-radius:12px;padding:18px 20px;margin-top:18px;min-height:72px}
#hasil:empty::before{content:"Jawaban Mbah muncul di sini.";color:var(--muted)}
.links{display:flex;flex-wrap:wrap;gap:8px 20px;margin-top:20px;font-size:15px}
.links a{color:var(--leaf-dark)}
.status{margin-top:14px;font-size:14px;color:var(--muted)}
footer{margin-top:36px;padding-top:14px;border-top:1px solid var(--line);font-size:14px;color:var(--muted)}
footer a{color:var(--leaf-dark)}
@media(max-width:480px){h1{font-size:32px}.wrap{padding:16px 14px 40px}}
@media(prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}}
</style></head>
<body><div class="wrap">
<header><svg width="30" height="30" viewBox="0 0 30 30" aria-hidden="true"><path d="M15 26 V12 M15 12 C15 6 11 3 5 3 C5 9 9 12 15 12 Z M15 12 C15 6 19 3 25 3 C25 9 21 12 15 12 Z" fill="none" stroke="#2e7d32" stroke-width="2" stroke-linecap="round"/></svg><span class="brand">Mbah Sawah</span><span class="badge">Hacksgiving 2026</span></header>
<main>
<h1>Tanya Mbah soal tanamanmu.</h1>
<p class="lede">Diagnosis Bahasa Indonesia. Riwayat tiap bedeng tersimpan.</p>
<form class="card" id="f">
<label for="in-tanaman">Tanaman</label><input id="in-tanaman" name="tanaman" value="cabai" autocomplete="off">
<label for="in-bedeng">Bedeng</label><input id="in-bedeng" name="bedeng" value="bedeng-2" autocomplete="off">
<label for="in-gejala">Gejala</label><textarea id="in-gejala" name="gejala" rows="3">daun cabai keriting dan menguning</textarea>
<button class="primary" type="submit">Tanya Mbah</button>
<div><button type="button" class="chip" onclick="isi('tomat','bedeng-3','daun tomat bercak coklat')">Tomat bercak</button><button type="button" class="chip" onclick="isi('padi','bedeng-1','daun padi menguning di ujung')">Padi menguning</button><button type="button" class="chip" onclick="isi('cabai','bedeng-2','daun cabai keriting dan menguning')">Cabai keriting</button></div>
</form>
<div id="hasil" role="status" aria-live="polite"></div>
<nav class="links" aria-label="Tautan"><a href="/cuaca">Cuaca Purwokerto 3 hari</a><a href="/bedeng?id=bedeng-2">Riwayat bedeng-2</a><a href="/health?format=json">Health</a><a href="https://github.com/soshixos/mbah-sawah">Kode di GitHub</a></nav>
<p class="status" id="js-status">Memeriksa Sprite…</p>
</main>
<footer>Paman tani galak yang hidup di Fly.io Sprite, pakai Managed OpenRouter. API JSON: tambah ?format=json.</footer>
</div>
<noscript><p style="max-width:680px;margin:0 auto;padding:0 18px">Form ini butuh JavaScript untuk bertanya. Tanpa JavaScript, halaman tetap bisa dibaca.</p></noscript>
<script>function isi(t,b,g){document.querySelector('[name=tanaman]').value=t;document.querySelector('[name=bedeng]').value=b;document.querySelector('[name=gejala]').value=g;}
fetch('/health').then(r=>r.json()).then(j=>{document.getElementById('js-status').textContent='Sprite hidup · panggilan LLM hari ini: '+j.panggilan_hari_ini+' dari 50.';}).catch(()=>{document.getElementById('js-status').textContent='Status Sprite tidak terbaca saat ini.';});
document.getElementById('f').addEventListener('submit',async e=>{e.preventDefault();const h=document.getElementById('hasil');const b=e.target.querySelector('button');b.disabled=true;h.textContent='Mbah lagi mikir…';const d={tanaman:e.target.tanaman.value,bedeng:e.target.bedeng.value,gejala:e.target.gejala.value};try{const r=await fetch('/diagnose',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)});const j=await r.json();h.textContent=j.hasil+'\\n\\n(Sumber: '+j.sumber+')';}catch(err){h.textContent='Gagal menghubungi Mbah: '+err;}b.disabled=false;});</script>
</body></html>"""

class H(BaseHTTPRequestHandler):
    def _send(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _send_html(self):
        b = HTML_PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        p = urlparse(self.path)
        q = parse_qs(p.query)
        if p.path == "/":
            if "application/json" in self.headers.get("Accept", "") or q.get("format") == ["json"]:
                self._send({"agent": "Mbah Sawah", "sprite": True,
                            "cara": "POST /diagnose {gejala, bedeng, tanaman}",
                            "lain": "GET /cuaca, GET /bedeng?id=bedeng-1, GET /health"})
            else:
                self._send_html()
        elif p.path == "/health":
            self._send({"ok": True, "model": MODEL, "panggilan_hari_ini": calls_today()})
        elif p.path == "/cuaca":
            self._send({"purwokerto_3_hari": cuaca()})
        elif p.path == "/bedeng":
            q = parse_qs(p.query)
            with DB_LOCK:
                c = db()
                try:
                    row = c.execute("SELECT tanaman, riwayat FROM bedeng WHERE id=?",
                                    (q.get("id", ["bedeng-1"])[0],)).fetchone()
                finally:
                    c.close()
            self._send({"bedeng": q.get("id", ["bedeng-1"])[0],
                        "tanaman": row[0] if row else None,
                        "riwayat": row[1] if row else "belum ada riwayat. Mbah belum kenal bedeng ini."})
        else:
            self._send({"gagal": "tidak dikenal"}, 404)

    def do_POST(self):
        if urlparse(self.path).path != "/diagnose":
            self._send({"gagal": "tidak dikenal"}, 404)
            return
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0))
        except Exception:
            self._send({"gagal": "JSON tidak valid"}, 400)
            return
        if not data.get("gejala"):
            self._send({"gagal": "isi gejala dulu"}, 400)
            return
        self._send(diagnose(data["gejala"], data.get("bedeng", "bedeng-1"), data.get("tanaman", "")))

    def log_message(self, *a):
        pass

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    print(f"Mbah Sawah jalan di port {port}, model {MODEL}")
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
