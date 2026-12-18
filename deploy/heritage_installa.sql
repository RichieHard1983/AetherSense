-- =====================================================================================
-- Installazione del progetto HERITAGE (parco archeologico di Arslantepe) sul server.
--
-- Da eseguire UNA VOLTA, DOPO aver installato e avviato la nuova versione della
-- piattaforma (Hibernate deve aver gia' aggiunto le colonne theme, device_id_label e
-- hmac_required alla tabella project). Prima: copia di sicurezza della base dati.
--
--   sudo -u postgres pg_dump DataStreamDB > ~/backup_prima_heritage.sql
--   sudo -u postgres psql DataStreamDB -v email_proprietario='<email dell'amministratore di HERITAGE>' \
--        -f deploy/heritage_installa.sql
--
-- Gli identificativi sono presi dalle sequence (nextval), come fa Hibernate, cosi' non
-- si scontrano con quelli gia' usati. Lo script si ferma senza fare nulla se HERITAGE
-- esiste gia'. Non crea utenti ne' chiavi: la chiave si genera con
-- POST /api/admin/api-keys/{id}/generate da superamministratore.
-- =====================================================================================
\set ON_ERROR_STOP on
BEGIN;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM project WHERE name = 'HERITAGE') THEN
    RAISE EXCEPTION 'HERITAGE esiste gia'': nessuna modifica';
  END IF;
END $$;

-- Progetto: tema terracotta, identificativo dei dispositivi = MAC, firma HMAC obbligatoria
INSERT INTO project(id, name, theme, device_id_label, hmac_required)
VALUES (nextval('project_seq'), 'HERITAGE', 'heritage', 'MacAddress', true);

-- VOLCANO mostra i MAC: con le pagine guidate dai dati serve l'etichetta esplicita
UPDATE project SET device_id_label = 'MacAddress' WHERE name = 'VOLCANO';

-- Tipo di dispositivo e grandezze del foglio di Arslantepe (payload_key = chiave del ponte)
INSERT INTO type_of_device(id, name) VALUES (nextval('type_of_device_seq'), 'ArslantepeNode');

CREATE TEMP TABLE nuove_spec(measurement text, unit text, component text, payload_key text,
                             min double precision, max double precision, ordine int);
INSERT INTO nuove_spec VALUES
 ('CO2',                   'ppm',   'CO2 sensor',           'co2concentration_ppm',   300, 5000, 1),
 ('PM 1.0',                'µg/m³', 'Particulate sensor',   'pm1_0_ugm3',               0, 1000, 2),
 ('PM 2.5',                'µg/m³', 'Particulate sensor',   'pm2_5_ugm3',               0, 1000, 3),
 ('PM 4.0',                'µg/m³', 'Particulate sensor',   'pm4_0_ugm3',               0, 1000, 4),
 ('PM 10.0',               'µg/m³', 'Particulate sensor',   'pm10_0_ugm3',              0, 1000, 5),
 ('Typical Particle Size', 'µm',    'Particulate sensor',   'typicalparticlesize_um',   0,   30, 6),
 ('Temperature',           '°C',    'Environmental sensor', 'temperature_celsius',    -40,   85, 7),
 ('Relative Humidity',     '%RH',   'Environmental sensor', 'humidity_percent',         0,  100, 8),
 ('Atmospheric Pressure',  'hPa',   'Environmental sensor', 'pressure_hpa',           300, 1100, 9);

WITH inserite AS (
  INSERT INTO spec(id, measurement, unit_of_measurement, component, payload_key, min, max)
  SELECT nextval('spec_seq'), measurement, unit, component, payload_key, min, max
  FROM nuove_spec ORDER BY ordine
  RETURNING id)
INSERT INTO type_of_device_specs(specs_id, type_of_device_id)
SELECT i.id, (SELECT id FROM type_of_device WHERE name = 'ArslantepeNode') FROM inserite i;

INSERT INTO project_tods(project_id, tods_id)
SELECT p.id, t.id FROM project p, type_of_device t
WHERE p.name = 'HERITAGE' AND t.name = 'ArslantepeNode';

-- I due dispositivi che trasmettono (MAC senza separatori, come li normalizza la piattaforma).
-- Attivi con proprietario: cosi' i pacchetti del ponte vengono salvati come dati.
INSERT INTO device(id, name, mac_address, latitude, longitude, project_id, tod_id,
                   email_owner, activated)
SELECT nextval('device_seq'), v.nome, v.mac, 38.3817, 38.3611, p.id, t.id,
       :'email_proprietario', true
FROM project p, type_of_device t,
     (VALUES ('Arslantepe DFCC', 'A0DD6C84DFCC'),
             ('Arslantepe E714', '10061CECE714')) AS v(nome, mac)
WHERE p.name = 'HERITAGE' AND t.name = 'ArslantepeNode';

-- Notifica del rischio chimico: allarme a 1, al massimo un messaggio ogni 60 minuti.
-- Il canale Telegram (chat id) si imposta dalla finestra "Alert Settings" della piattaforma.
INSERT INTO alert_config_signal(id, project_id, signal_key, trigger_value, interval_min)
SELECT nextval('alert_config_signal_seq'), p.id, 'chemical_risk_alarm', 1, 60
FROM project p WHERE p.name = 'HERITAGE';

COMMIT;

SELECT id, name, theme, device_id_label, hmac_required FROM project ORDER BY id;
SELECT d.name, d.mac_address, d.activated FROM device d
JOIN project p ON p.id = d.project_id WHERE p.name = 'HERITAGE';
