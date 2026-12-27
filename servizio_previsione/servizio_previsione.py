"""
Servizio di previsione del rischio chimico per il progetto HERITAGE (Arslantepe).

La piattaforma AetherSense, a ogni misura ricevuta da un dispositivo HERITAGE,
chiama  POST /previsione  con CO2 e umidita'. Il servizio:
  1. tiene per ogni dispositivo le ultime 31 misure (serve un'ora di storia:
     una misura ogni ~2 minuti, come nei dati usati per addestrare il modello);
  2. calcola le stesse grandezze della pipeline di analisi
     (medie mobili, variazione nell'ultima ora, ora e mese locali);
  3. restituisce la probabilita' di un episodio critico entro 1-2 ore
     (CO2 > 500 ppm e umidita' > 60%) e il livello di allarme, confrontando la
     probabilita' con la soglia della stagione corrente.

Solo libreria standard + pandas + scikit-learn + joblib (gli stessi della pipeline).

Avvio:
    python servizio_previsione.py                       # porta 8091
    python servizio_previsione.py --porta 8091 --modello modelli_allarme.pkl

Prova veloce:
    curl -s localhost:8091/salute
"""
import argparse
import json
import math
import threading
from collections import deque
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import joblib
import pandas as pd

# ---------------------------------------------------------------------------
# Parametri: devono restare identici a quelli della pipeline (arslantepe_pipeline_v5.py)
# ---------------------------------------------------------------------------
COLONNE = ["co2", "humidity", "co2_trend", "co2_ma15", "co2_ma30",
           "humidity_trend", "humidity_ma15", "ora", "mese"]
CAMPIONI_STORIA = 31                 # shift(30) richiede 31 misure
RANGE_VALIDI = {"co2": (300, 5000), "humidity": (0, 100)}
# Ora e mese come nei dati di addestramento, cioe' come scritti nel foglio: ora della Turchia
# (UTC+3, senza ora legale), verificata sui dati. Il ponte converte con lo stesso fuso, per cui
# l'ora ricostruita qui coincide con quella del foglio usata in addestramento.
FUSO_SITO = timezone(timedelta(hours=3))
BUCO_MASSIMO = timedelta(minutes=30)      # oltre: la storia non e' piu' contigua

# Chiavi del dizionario dei segnali della piattaforma
CHIAVE_CO2 = "co2concentration_ppm"
CHIAVE_UMIDITA = "humidity_percent"

# Soglie concordate con il ricercatore (capitolo 7 della tesi)
SOGLIA_ATTENZIONE = 0.70
SOGLIE_STAGIONALI = {  # mese -> soglia di allarme
    **{m: 0.90 for m in (6, 7, 8, 9, 10)},   # misurata sui dati giugno-ottobre
    **{m: 0.93 for m in (3, 4, 5)},          # stima prudenziale
    **{m: 0.95 for m in (11, 12, 1, 2)},     # stima prudenziale
}


class Previsore:
    def __init__(self, file_modello):
        caricato = joblib.load(file_modello)
        # il file della pipeline contiene piu' modelli: qui serve solo quello chimico
        self.modello = caricato["modello_chimico"] if isinstance(caricato, dict) else caricato
        nomi = list(getattr(self.modello, "feature_names_in_", COLONNE))
        if nomi != COLONNE:
            raise ValueError(f"Il modello si aspetta {nomi}, il servizio calcola {COLONNE}")
        meta = Path(file_modello).with_suffix(".json")
        self.info = json.loads(meta.read_text(encoding="utf-8")) if meta.exists() else {}
        # le soglie stagionali si correggono nel file .json, senza toccare il codice
        self.soglie = dict(SOGLIE_STAGIONALI)
        for mese, valore in self.info.get("soglie_mensili", {}).items():
            self.soglie[int(mese)] = float(valore)
        self.storie = {}          # dispositivo -> deque di (istante, co2, umidita')
        self.lock = threading.Lock()

    @staticmethod
    def _valido(nome, valore, precedente):
        lo, hi = RANGE_VALIDI[nome]
        if valore is None or not math.isfinite(valore) or not lo <= valore <= hi:
            return precedente        # come la pipeline: il valore errato non entra
        return valore

    def aggiungi(self, dispositivo, istante, co2, umidita):
        with self.lock:
            storia = self.storie.setdefault(dispositivo, deque(maxlen=CAMPIONI_STORIA))
            if storia:
                ultimo = storia[-1][0]
                if istante <= ultimo:
                    return None, "misura non successiva all'ultima: ignorata"
                if istante - ultimo > BUCO_MASSIMO:
                    storia.clear()
            prec_co2 = storia[-1][1] if storia else None
            prec_um = storia[-1][2] if storia else None
            co2 = self._valido("co2", co2, prec_co2)
            umidita = self._valido("humidity", umidita, prec_um)
            if co2 is None or umidita is None:
                return None, "valori mancanti o fuori range"
            storia.append((istante, co2, umidita))
            if len(storia) < CAMPIONI_STORIA:
                return None, f"storia insufficiente ({len(storia)}/{CAMPIONI_STORIA} misure)"
            return list(storia), None

    @staticmethod
    def grandezze(storia):
        co2 = [s[1] for s in storia]
        um = [s[2] for s in storia]
        locale = storia[-1][0].astimezone(FUSO_SITO)
        return {
            "co2": co2[-1],
            "humidity": um[-1],
            "co2_trend": co2[-1] - co2[-31],
            "co2_ma15": sum(co2[-15:]) / 15,
            "co2_ma30": sum(co2[-30:]) / 30,
            "humidity_trend": um[-1] - um[-31],
            "humidity_ma15": sum(um[-15:]) / 15,
            "ora": locale.hour,
            "mese": locale.month,
        }

    def prevedi(self, dispositivo, istante, co2, umidita):
        storia, motivo = self.aggiungi(dispositivo, istante, co2, umidita)
        risposta = {"dispositivo": dispositivo, "versione_modello": self.info.get("versione", "?")}
        if storia is None:
            risposta.update(pronto=False, motivo=motivo)
            return risposta
        x = self.grandezze(storia)
        p = float(self.modello.predict_proba(pd.DataFrame([x], columns=COLONNE))[0][1])
        soglia = self.soglie[x["mese"]]
        livello = "ROSSO" if p >= soglia else "GIALLO" if p >= SOGLIA_ATTENZIONE else "VERDE"
        risposta.update(pronto=True, probabilita=round(p, 4), soglia=soglia,
                        allarme=p >= soglia, livello=livello, grandezze=x)
        return risposta


def leggi_istante(testo):
    t = datetime.fromisoformat(str(testo).replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("timestamp senza fuso orario")
    return t


def crea_gestore(previsore):
    class Gestore(BaseHTTPRequestHandler):
        def _rispondi(self, codice, corpo):
            dati = json.dumps(corpo, ensure_ascii=False).encode("utf-8")
            self.send_response(codice)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(dati)))
            self.end_headers()
            self.wfile.write(dati)

        def do_GET(self):
            if self.path == "/salute":
                self._rispondi(200, {"stato": "ok", "modello": previsore.info,
                                     "dispositivi": len(previsore.storie)})
            else:
                self._rispondi(404, {"errore": "percorso sconosciuto"})

        def do_POST(self):
            if self.path != "/previsione":
                self._rispondi(404, {"errore": "percorso sconosciuto"})
                return
            try:
                n = int(self.headers.get("Content-Length", 0))
                r = json.loads(self.rfile.read(n) or b"{}")
                misure = r.get("misure", {})
                risposta = previsore.prevedi(
                    str(r["dispositivo"]).upper(),
                    leggi_istante(r["timestamp"]),
                    _numero(misure.get(CHIAVE_CO2)),
                    _numero(misure.get(CHIAVE_UMIDITA)))
                self._rispondi(200, risposta)
            except (KeyError, ValueError, TypeError) as e:
                self._rispondi(400, {"errore": f"richiesta non valida: {e}"})

        def log_message(self, formato, *args):   # una riga per richiesta, senza rumore
            pass

    return Gestore


def _numero(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--porta", type=int, default=8091)
    a.add_argument("--host", default="127.0.0.1")
    a.add_argument("--modello", default=str(Path(__file__).with_name("modelli_allarme.pkl")))
    args = a.parse_args()
    previsore = Previsore(args.modello)
    print(f"Modello: {previsore.info or args.modello}")
    print(f"Servizio di previsione in ascolto su http://{args.host}:{args.porta}")
    ThreadingHTTPServer((args.host, args.porta), crea_gestore(previsore)).serve_forever()


if __name__ == "__main__":
    main()
