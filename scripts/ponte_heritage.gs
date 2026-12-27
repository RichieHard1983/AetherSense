/**
 * Ponte foglio di calcolo -> AetherSense (dispositivi di Arslantepe nel progetto VOLCANO).
 *
 * I dispositivi di Arslantepe scrivono le misure nel foglio "Arslantepe Site
 * Sensors", una scheda per dispositivo (il nome della scheda e' il MAC address).
 * La piattaforma non legge il foglio: questo script ne legge le righe nuove e le
 * invia a POST /api/packets con chiave del progetto, marca temporale e firma HMAC.
 *
 * INSTALLAZIONE (una volta sola)
 *  1. In un foglio proprio (anche vuoto): Estensioni > Apps Script, incollare
 *     questo file. Il foglio originale dei ricercatori non viene modificato:
 *     lo script lo apre in sola lettura tramite il suo ID.
 *  2. Impostazioni progetto > Proprieta' script, aggiungere:
 *       FOGLIO_ORIGINE_ID    ID del foglio "Arslantepe Site Sensors" (la parte
 *                            dell'indirizzo fra /d/ e /edit); se manca, lo
 *                            script legge il foglio in cui e' installato
 *       AETHERSENSE_URL      https://sensors.joinyourteam.it/api/packets
 *       AETHERSENSE_API_KEY  chiave del progetto VOLCANO
 *       PROJECT_ID           facoltativa, default 101 (VOLCANO)
 *     (la chiave NON va scritta in questo file).
 *  3. Eseguire una volta `inizializza` : segna come gia' inviate le righe
 *     esistenti (lo storico si carica a parte con carica_storico_heritage.py).
 *  4. Eseguire una volta `installaAttivatore` : invio automatico ogni 5 minuti.
 *
 * Per provare senza inviare nulla: eseguire `provaSenzaInviare` e leggere il log.
 */

var CONFIG = {
  // Arslantepe sta nel progetto VOLCANO (id 101). Sostituibile con la proprieta' PROJECT_ID.
  projectId: Number(PropertiesService.getScriptProperties().getProperty('PROJECT_ID') || 101),
  typeOfDevice: 'ArslantepeNode',
  // Coordinate del sito, usate dalla piattaforma per attivare il dispositivo.
  latitude: 38.3817,
  longitude: 38.3611,
  // Un pacchetto alla volta, in ordine di tempo: il servizio di previsione ignora le misure
  // non successive all'ultima ricevuta, e con invii in parallelo l'ordine non e' garantito.
  // Nginx ammette 60 richieste al minuto per indirizzo: con 1,2 secondi di pausa sono meno
  // di 50 al minuto. Ogni 5 minuti arrivano poche righe nuove per scheda;
  // 100 righe per esecuzione restano entro i 6 minuti di Apps Script. Un rifiuto per troppe
  // richieste ferma l'invio senza perdere righe: riprende all'esecuzione successiva.
  righePerEsecuzione: 100,
  pacchettiInParallelo: 1,
  pausaFraBlocchiMs: 1200
};

// Intestazione della colonna -> chiave del dizionario dei segnali della piattaforma.
// Le schede piu' vecchie e piu' nuove usano intestazioni diverse: si riconoscono qui.
var COLONNE = [
  { re: /co2/i,                      chiave: 'co2concentration_ppm' },
  { re: /pm\s*1\.0/i,                chiave: 'pm1_0_ugm3' },
  { re: /pm\s*2\.5/i,                chiave: 'pm2_5_ugm3' },
  { re: /pm\s*4\.0/i,                chiave: 'pm4_0_ugm3' },
  { re: /pm\s*10\.0/i,               chiave: 'pm10_0_ugm3' },
  { re: /particle\s*size/i,          chiave: 'typicalparticlesize_um' },
  { re: /temp/i,                     chiave: 'temperature_celsius' },
  { re: /(humidity|umidity)/i,       chiave: 'humidity_percent' },
  { re: /press/i,                    chiave: 'pressure_hpa' }
];

var SCHEDA_DISPOSITIVO = /^[0-9A-F]{12}$/i;   // dopo aver tolto ':' e '-' (es. A0:DD:6C:84:DF:CC)

/** MAC della scheda senza separatori: 'A0:DD:6C:84:DF:CC' -> 'A0DD6C84DFCC'. */
function mac_(sh) {
  return sh.getName().replace(/[^0-9A-F]/gi, '').toUpperCase();
}

// ---------------------------------------------------------------- comandi

function inizializza() {
  var props = PropertiesService.getScriptProperties();
  schedeDispositivi_().forEach(function (sh) {
    props.setProperty(chiaveRiga_(sh), String(sh.getLastRow()));
    Logger.log(mac_(sh) + ': si parte dopo la riga ' + sh.getLastRow());
  });
}

function installaAttivatore() {
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'inviaRigheNuove') ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('inviaRigheNuove').timeBased().everyMinutes(5).create();
}

function inviaRigheNuove() {
  esegui_(true);
}

function provaSenzaInviare() {
  esegui_(false);
}

// ---------------------------------------------------------------- logica

function esegui_(invia) {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(1000)) return;           // un'esecuzione alla volta
  try {
    var props = PropertiesService.getScriptProperties();
    var url = props.getProperty('AETHERSENSE_URL');
    var key = props.getProperty('AETHERSENSE_API_KEY');
    if (invia && (!url || !key)) throw new Error('Mancano AETHERSENSE_URL o AETHERSENSE_API_KEY');
    var tz = foglio_().getSpreadsheetTimeZone();

    schedeDispositivi_().forEach(function (sh) {
      var ultima = Number(props.getProperty(chiaveRiga_(sh)) || 1);
      var fine = Math.min(sh.getLastRow(), ultima + CONFIG.righePerEsecuzione);
      if (fine <= ultima) return;

      var intest = sh.getRange(1, 1, 1, sh.getLastColumn()).getValues()[0];
      var righe = sh.getRange(ultima + 1, 1, fine - ultima, intest.length).getValues();
      var pacchetti = righe.map(function (r) { return pacchetto_(mac_(sh), intest, r, tz); });

      if (!invia) {
        Logger.log(mac_(sh) + ': ' + pacchetti.length + ' righe, esempio:\n' +
                   JSON.stringify(pacchetti.filter(Boolean)[0], null, 2));
        return;
      }

      // Invio a blocchi; ci si ferma al primo errore senza saltare righe.
      var inviate = 0;
      for (var i = 0; i < pacchetti.length; i += CONFIG.pacchettiInParallelo) {
        var blocco = pacchetti.slice(i, i + CONFIG.pacchettiInParallelo);
        var richieste = blocco.filter(Boolean).map(function (p) { return richiesta_(url, key, p); });
        var risposte = richieste.length ? UrlFetchApp.fetchAll(richieste) : [];
        var esito = controlla_(mac_(sh), risposte);
        if (!esito) break;
        inviate += blocco.length;
        Utilities.sleep(CONFIG.pausaFraBlocchiMs);
      }
      props.setProperty(chiaveRiga_(sh), String(ultima + inviate));
      Logger.log(mac_(sh) + ': inviate ' + inviate + ' righe (fino alla ' + (ultima + inviate) + ')');
    });
  } finally {
    lock.releaseLock();
  }
}

/** Costruisce il pacchetto di una riga; null se la riga non ha data o misure. */
function pacchetto_(mac, intest, riga, tz) {
  var data = null, ora = null, payload = {};
  for (var c = 0; c < intest.length; c++) {
    var nome = String(intest[c] || '').trim();
    var v = riga[c];
    if (!nome || v === '' || v === null) continue;
    if (/^local data & time$/i.test(nome)) { data = v; continue; }
    if (/^local data$/i.test(nome))        { data = v; continue; }
    if (/^local time$/i.test(nome))        { ora = v;  continue; }
    for (var k = 0; k < COLONNE.length; k++) {
      if (COLONNE[k].re.test(nome)) {
        var num = numero_(v, tz);
        if (num !== null) payload[COLONNE[k].chiave] = num;
        break;
      }
    }
  }
  var ts = istante_(data, ora, tz);
  if (!ts || Object.keys(payload).length === 0) return null;
  return {
    macAddress: mac,
    typeOfDevice: CONFIG.typeOfDevice,
    projectId: CONFIG.projectId,
    latitude: CONFIG.latitude,
    longitude: CONFIG.longitude,
    timestamp: ts.toISOString(),
    payload: payload
  };
}

/**
 * Data e ora del foglio -> istante UTC.
 * Le ore del foglio sono quelle della Turchia (UTC+3, senza ora legale), nonostante
 * l'intestazione "Rome: UTC+1" dello script che lo compila: verificato confrontando l'ultima
 * riga con l'ora attuale e l'andamento della pressione con la stazione meteo, in inverno e in
 * estate. Si legge l'ora come appare nel foglio e la si interpreta in quel fuso.
 */
var FUSO_DATI = 'Europe/Istanbul';

function istante_(data, ora, tz) {
  if (!(data instanceof Date)) return null;
  var giorno = Utilities.formatDate(data, tz, 'yyyy-MM-dd');
  var testoOra = ora === null ? Utilities.formatDate(data, tz, 'HH:mm:ss')
               : ora instanceof Date ? Utilities.formatDate(ora, tz, 'HH:mm:ss')
               : String(ora).trim();
  return Utilities.parseDate(giorno + ' ' + testoOra, FUSO_DATI, 'yyyy-MM-dd HH:mm:ss');
}

/**
 * Valore di una cella -> numero. Gestisce "5,20" e le celle che Fogli ha letto come orario
 * (5.20 diventato 5:20). L'orario va letto nel fuso del foglio: con getHours() le date del
 * 1899 usate da Fogli per gli orari risentono dell'ora solare storica e 5:20 diventa 6:16.
 */
function numero_(v, tz) {
  if (typeof v === 'number') return isFinite(v) ? v : null;
  if (v instanceof Date) return parseFloat(Utilities.formatDate(v, tz, 'H.mm'));
  var n = parseFloat(String(v).replace(',', '.'));
  return isFinite(n) ? n : null;
}

function richiesta_(url, key, p) {
  var corpo = JSON.stringify(p);  // solo caratteri ASCII: la firma e' calcolata su questi byte
  var firma = Utilities.computeHmacSha256Signature(corpo, key)
      .map(function (b) { return ('0' + (b & 0xff).toString(16)).slice(-2); }).join('');
  return {
    url: url, method: 'post', contentType: 'application/json', payload: corpo,
    headers: { 'X-API-Key': key, 'X-HMAC-Signature': firma },
    muteHttpExceptions: true
  };
}

/** true se tutte le risposte sono DATA; altrimenti registra il motivo e restituisce false. */
function controlla_(mac, risposte) {
  for (var i = 0; i < risposte.length; i++) {
    var codice = risposte[i].getResponseCode();
    var testo = risposte[i].getContentText();
    if (codice === 200 && testo.indexOf('DATA') >= 0) continue;
    var motivo = codice === 429 || codice === 503 ? 'troppe richieste (limite di Nginx), si riprova dopo'
               : codice === 403 ? 'dispositivo di un altro progetto'
               : codice === 401 ? 'chiave o firma rifiutata'
               : codice === 400 ? 'pacchetto non valido'
               : testo.indexOf('NEW_DEVICE') >= 0 ? 'dispositivo non registrato in HERITAGE'
               : testo.indexOf('ACTIVATION') >= 0 ? 'dispositivo da attivare (manca proprietario)'
               : 'risposta inattesa';
    Logger.log(mac + ': fermo - ' + motivo + ' (HTTP ' + codice + ' ' + testo + ')');
    return false;
  }
  return true;
}

/** Foglio da leggere: l'originale indicato da FOGLIO_ORIGINE_ID, altrimenti questo. */
function foglio_() {
  var id = PropertiesService.getScriptProperties().getProperty('FOGLIO_ORIGINE_ID');
  return id ? SpreadsheetApp.openById(id) : SpreadsheetApp.getActive();
}

function schedeDispositivi_() {
  return foglio_().getSheets().filter(function (sh) {
    return SCHEDA_DISPOSITIVO.test(mac_(sh));
  });
}

function chiaveRiga_(sh) {
  return 'riga_' + mac_(sh);
}
