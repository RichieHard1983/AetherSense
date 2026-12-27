"""
Carica lo storico di Arslantepe nella piattaforma (progetto HERITAGE).

Legge il file Excel esportato dal foglio "Arslantepe Site Sensors" (una scheda
per dispositivo, nome della scheda = MAC address) e invia ogni riga a
POST /api/packets con chiave del progetto, marca temporale e firma HMAC:
gli stessi pacchetti che invia il ponte Apps Script (ponte_heritage.gs).
Serve anche come prova completa sulla piattaforma locale.

Uso (Git Bash):
    ./crea_chiave_heritage.sh               # una volta: crea la chiave (file escluso da git)
    python carica_storico_heritage.py "Arslantepe Site Sensors.xlsx" --limite 5     # prova
    python carica_storico_heritage.py "Arslantepe Site Sensors.xlsx"                # tutto

Opzioni: --url (default http://localhost:8090/api/packets), --fuso (fuso orario
delle date del foglio, default Europe/Istanbul = UTC+3), --dispositivo MAC, --limite N.
Riprende da dove si era fermato grazie al file avanzamento_storico.json.
"""
import argparse
import hashlib
import hmac
import json
import os
import re
import sys
from time import sleep
from datetime import datetime, time
from zoneinfo import ZoneInfo

import openpyxl
import requests

TYPE_OF_DEVICE = "ArslantepeNode"
LATITUDE, LONGITUDE = 38.3817, 38.3611
SCHEDA_DISPOSITIVO = re.compile(r"^[0-9A-F]{12}$", re.I)
AVANZAMENTO = "avanzamento_storico.json"

COLONNE = [
    (re.compile(r"co2", re.I), "co2concentration_ppm"),
    (re.compile(r"pm\s*1\.0", re.I), "pm1_0_ugm3"),
    (re.compile(r"pm\s*2\.5", re.I), "pm2_5_ugm3"),
    (re.compile(r"pm\s*4\.0", re.I), "pm4_0_ugm3"),
    (re.compile(r"pm\s*10\.0", re.I), "pm10_0_ugm3"),
    (re.compile(r"particle\s*size", re.I), "typicalparticlesize_um"),
    (re.compile(r"temp", re.I), "temperature_celsius"),
    (re.compile(r"(humidity|umidity)", re.I), "humidity_percent"),
    (re.compile(r"press", re.I), "pressure_hpa"),
]


def numero(v):
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, time):                      # 5.20 letto da Excel come orario 5:20
        return v.hour + v.minute / 100
    try:
        return float(str(v).replace(",", "."))
    except ValueError:
        return None


def istante(data, ora, fuso):
    if not isinstance(data, datetime):
        return None
    if ora is not None:
        if not isinstance(ora, time):
            try:
                ora = time.fromisoformat(str(ora).strip())
            except ValueError:
                return None
        data = datetime.combine(data.date(), ora)
    return data.replace(tzinfo=fuso).astimezone(ZoneInfo("UTC"))


def pacchetto(mac, intest, riga, fuso, progetto):
    data = ora = None
    payload = {}
    for nome, v in zip(intest, riga):
        nome = str(nome or "").strip()
        if not nome or v in (None, ""):
            continue
        low = nome.lower()
        if low in ("local data & time", "local data"):
            data = v
            continue
        if low == "local time":
            ora = v
            continue
        for regex, chiave in COLONNE:
            if regex.search(nome):
                n = numero(v)
                if n is not None:
                    payload[chiave] = n
                break
    ts = istante(data, ora, fuso)
    if ts is None or not payload:
        return None
    return {
        "macAddress": mac,
        "typeOfDevice": TYPE_OF_DEVICE,
        "projectId": progetto,
        "latitude": LATITUDE,
        "longitude": LONGITUDE,
        "timestamp": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "payload": payload,
    }


def invia(sessione, url, chiave, p, pausa):
    corpo = json.dumps(p, separators=(",", ":"))          # solo ASCII
    firma = hmac.new(chiave.encode(), corpo.encode(), hashlib.sha256).hexdigest()
    attesa = 5
    while True:
        r = sessione.post(url, data=corpo, timeout=30, headers={
            "Content-Type": "application/json", "X-API-Key": chiave, "X-HMAC-Signature": firma})
        if r.status_code not in (429, 503) or attesa > 300:
            break
        print(f"  troppe richieste (HTTP {r.status_code}): attendo {attesa} s", flush=True)
        sleep(attesa)                                 # limite di Nginx su /api/packets
        attesa *= 2
    if pausa:
        sleep(pausa)
    return r.status_code, r.text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("excel")
    ap.add_argument("--url", default="http://localhost:8090/api/packets")
    # le ore del foglio sono quelle della Turchia (UTC+3, senza ora legale), verificato
    ap.add_argument("--fuso", default="Europe/Istanbul")
    ap.add_argument("--dispositivo")
    ap.add_argument("--limite", type=int)
    ap.add_argument("--file-chiave", help="file con la chiave del progetto (non va nel repository)")
    ap.add_argument("--progetto", type=int, default=101, help="101 = VOLCANO, dove stanno i dispositivi di Arslantepe")
    # sul server Nginx limita la frequenza: una pausa fra un invio e l'altro (secondi)
    ap.add_argument("--pausa", type=float, default=0.0)
    # invia solo le righe con ora precedente a questo istante UTC (es. 2026-12-27T16:39:29Z):
    # le righe successive le ha gia' inviate il ponte
    ap.add_argument("--fino")
    a = ap.parse_args()

    chiave = os.environ.get("API_KEY_HERITAGE")
    file_chiave = a.file_chiave or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "chiave_heritage.txt")
    if not chiave and os.path.exists(file_chiave):
        chiave = open(file_chiave, encoding="ascii").read().strip()
    if not chiave:
        sys.exit("Manca la chiave: eseguire prima ./crea_chiave_heritage.sh")
    fuso = ZoneInfo(a.fuso)
    fino = a.fino and datetime.fromisoformat(a.fino.replace("Z", "+00:00")).strftime("%Y-%m-%dT%H:%M:%SZ")
    fatto = json.load(open(AVANZAMENTO)) if os.path.exists(AVANZAMENTO) else {}
    sessione = requests.Session()

    wb = openpyxl.load_workbook(a.excel, read_only=True)
    for ws in wb.worksheets:
        mac = re.sub(r"[^0-9A-Fa-f]", "", ws.title).upper()   # anche "A0:DD:6C:84:DF:CC"
        if not SCHEDA_DISPOSITIVO.match(mac) or (a.dispositivo and mac.upper() != a.dispositivo.upper()):
            continue
        righe = ws.iter_rows(values_only=True)
        intest = next(righe)
        gia = fatto.get(mac, 0)
        inviate = scartate = 0
        for n, riga in enumerate(righe, start=1):
            if n <= gia:
                continue
            if a.limite and inviate >= a.limite:
                break
            p = pacchetto(mac, intest, riga, fuso, a.progetto)
            if p is not None and fino and p["timestamp"] >= fino:
                p = None
            if p is None:
                scartate += 1
            else:
                try:
                    codice, testo = invia(sessione, a.url, chiave, p, a.pausa)
                except requests.RequestException as e:   # si salva il punto e si puo' riprendere
                    print(f"{mac}: fermo alla riga {n + 1} - piattaforma non raggiungibile ({e})")
                    break
                if codice != 200 or "DATA" not in testo:
                    print(f"{mac}: fermo alla riga {n + 1} - HTTP {codice} {testo}")
                    print("  NEW_DEVICE = dispositivo non registrato in HERITAGE; "
                          "ACTIVATION = dispositivo senza proprietario; 401 = chiave o firma sbagliata; "
                          "403 = dispositivo di un altro progetto")
                    break
                inviate += 1
            fatto[mac] = n
            if n % 500 == 0:
                json.dump(fatto, open(AVANZAMENTO, "w"))
                print(f"{mac}: riga {n + 1}", flush=True)
        json.dump(fatto, open(AVANZAMENTO, "w"))
        print(f"{mac}: inviate {inviate}, scartate {scartate} (senza data o misure)")


if __name__ == "__main__":
    main()
