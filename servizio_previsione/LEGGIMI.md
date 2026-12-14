# Servizio di previsione del rischio chimico (HERITAGE)

Calcola, a ogni misura di un dispositivo di Arslantepe, la probabilita' di un
episodio critico (CO2 > 500 ppm e umidita' > 60%) entro 1-2 ore, con il modello
chimico della tesi. La piattaforma lo chiama da `PredictionClient` e salva il
risultato come segnale derivato `chemical_risk_probability` (in %), piu'
l'indicatore `chemical_risk_alarm` per le misure recenti.

## Avvio

    pip install pandas scikit-learn==1.8.0 joblib
    python servizio_previsione.py            # http://127.0.0.1:8091

Nella piattaforma: variabile d'ambiente `PREDICTION_URL=http://127.0.0.1:8091`
(vuota = servizio disattivato) e `prediction.projects=HERITAGE` in
`application.properties`.

## API

* `GET /salute` -> stato e versione del modello
* `POST /previsione` con
  `{"dispositivo": "A0DD6C84DFCC", "timestamp": "2026-06-01T10:00:00Z",
    "misure": {"co2concentration_ppm": 512.3, "humidity_percent": 63.1}}`
  -> `{"pronto": true, "probabilita": 0.93, "soglia": 0.90, "allarme": true,
       "livello": "ROSSO", ...}`; `"pronto": false` nella prima ora di storia.

## Scelte

* Le grandezze sono calcolate per numero di misure (30 = un'ora a una misura
  ogni 2 minuti), come nella pipeline di analisi.
* La storia e' tenuta in memoria per dispositivo: dopo un riavvio, o dopo un
  buco di oltre 30 minuti, servono di nuovo 31 misure.
* Soglia di allarme stagionale: 0,90 giugno-ottobre (misurata), 0,93
  marzo-maggio e 0,95 novembre-febbraio (stime prudenziali); attenzione a 0,70.
* Verifica: sui dati 24/04-29/10/2026 il servizio, alimentato riga per riga,
  produce le stesse probabilita' della pipeline su tutte le 126.086 righe in
  comune (differenza massima 0).
