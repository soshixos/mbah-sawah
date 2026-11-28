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
                         "https://api.sprites.dev/v1/gateway/openrouter/KKvo396VCmtc74u6cf-QAw")
OPENROUTER_KEY = os.environ.get("OPENROUTER_API_KEY", "")

SYSTEM = ("Kamu Mbah Sawah, paman tani galak dari Purwokerto. Jawab Bahasa "
          "Indonesia, ringkas, maksimal 5 kalimat. Sebut: kemungkinan penyakit/"
          "hama, tingkat yakin (rendah/sedang/tinggi), dan 1 tindakan hari ini. "
          "Kalau tidak yakin, bilang tidak yakin. Jangan mengarang obat kimia.")

def db():
    c = sqlite3.connect(DB, timeout=10)
    c.execute("CREATE TABLE IF NOT EXISTS bedeng (id TEXT PRIMARY KEY, tanaman TEXT, riwayat TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS diagnosis (hash TEXT PRIMARY KEY, gejala TEXT, hasil TEXT, ts TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS calls (day TEXT PRIMARY KEY, n INTEGER)")
    c.commit()
    return c

def calls_today(c):
    c.execute("INSERT OR IGNORE INTO calls VALUES (?,0)", (str(date.today()),))
    return c.execute("SELECT n FROM calls WHERE day=?", (str(date.today()),)).fetchone()[0]

def llm(prompt, vision=False):
    """Satu panggilan LLM hemat. Gateway Sprite diutamakan, tanpa key di box."""
    c = db()
    if calls_today(c) >= DAILY_BUDGET:
        c.close()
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
        c.close()
        return None, "tanpa-konektor"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            out = json.loads(r.read())["choices"][0]["message"]["content"]
    except Exception as e:
        c.close()
        return None, f"gagal: {e}"
    c.execute("UPDATE calls SET n=n+1 WHERE day=?", (str(date.today()),))
    c.commit(); c.close()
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
    c = db()
    row = c.execute("SELECT hasil FROM diagnosis WHERE hash=?", (h,)).fetchone()
    if row:
        c.close()
        return {"hasil": row[0], "sumber": "cache", "bedeng": bedeng}
    c.close()  # tutup dulu: llm() buka koneksi sendiri, SQLite mengunci bila 2 koneksi bersamaan
    hasil, status = llm(f"Tanaman: {tanaman or 'tidak disebut'}. Gejala: {gejala}. Diagnosis?", vision=False)
    if hasil is None:
        return {"hasil": "Mbah lagi hemat panggilan. Coba lagi besok, atau pakai mode teks.", "sumber": status, "bedeng": bedeng}
    c = db()
    c.execute("INSERT OR REPLACE INTO diagnosis VALUES (?,?,?,date('now'))", (h, gejala, hasil))
    old = c.execute("SELECT riwayat FROM bedeng WHERE id=?", (bedeng,)).fetchone()
    riwayat = (old[0] + "\n" if old else "") + f"{date.today()}: {gejala} -> {hasil[:120]}"
    c.execute("INSERT OR REPLACE INTO bedeng VALUES (?,?,?)", (bedeng, tanaman, riwayat))
    c.commit(); c.close()
    return {"hasil": hasil, "sumber": "llm:" + MODEL, "bedeng": bedeng}

class H(BaseHTTPRequestHandler):
    def _send(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        p = urlparse(self.path)
        if p.path == "/":
            self._send({"agent": "Mbah Sawah", "sprite": True,
                        "cara": "POST /diagnose {gejala, bedeng, tanaman}",
                        "lain": "GET /cuaca, GET /bedeng?id=bedeng-1, GET /health"})
        elif p.path == "/health":
            self._send({"ok": True, "model": MODEL, "panggilan_hari_ini": calls_today(db())})
        elif p.path == "/cuaca":
            self._send({"purwokerto_3_hari": cuaca()})
        elif p.path == "/bedeng":
            q = parse_qs(p.query)
            c = db()
            row = c.execute("SELECT tanaman, riwayat FROM bedeng WHERE id=?",
                            (q.get("id", ["bedeng-1"])[0],)).fetchone()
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
