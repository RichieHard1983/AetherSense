-- =====================================================================================
-- Dispositivi di Arslantepe nel progetto VOLCANO (decisione dell'azienda: Arslantepe fa
-- parte della sensoristica multiparametrica di VOLCANO, nessun progetto nuovo).
--
-- Da eseguire UNA VOLTA, DOPO aver installato e avviato la nuova versione della piattaforma
-- (Hibernate deve aver aggiunto le colonne theme, device_id_label e hmac_required a project).
-- Prima creare dall'interfaccia l'utente "Arslantepe Master User" in VOLCANO e annotarne
-- l'email: i dispositivi gli vengono assegnati come proprietario. Poi:
--
--   sudo -u postgres pg_dump -Fc DataStreamDB > ~/backup_prima_arslantepe.dump
--   sudo -u postgres psql DataStreamDB -v email_proprietario='<email dell utente>' \
--        -f deploy/arslantepe_installa.sql
--
-- Gli identificativi vengono dalle sequence (nextval), come fa Hibernate. Lo script si ferma
-- senza modificare nulla se il tipo ArslantepeNode esiste gia'.
-- La chiave API di VOLCANO NON va rigenerata se la usano gia' altri dispositivi: rigenerarla
-- invalida quella vecchia.
-- =====================================================================================
\set ON_ERROR_STOP on
BEGIN;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM type_of_device WHERE name = 'ArslantepeNode') THEN
    RAISE EXCEPTION 'ArslantepeNode esiste gia'': nessuna modifica';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM project WHERE name = 'VOLCANO') THEN
    RAISE EXCEPTION 'progetto VOLCANO non trovato';
  END IF;
END $$;

-- VOLCANO mostra i MAC: con le pagine guidate dai dati serve l'etichetta esplicita
UPDATE project SET device_id_label = 'MacAddress' WHERE name = 'VOLCANO';

-- Tipo di dispositivo con le grandezze del foglio (payload_key = chiave inviata dal ponte)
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
WHERE p.name = 'VOLCANO' AND t.name = 'ArslantepeNode';

-- I due dispositivi che trasmettono (MAC senza separatori, come li normalizza la piattaforma),
-- attivi e assegnati all'Arslantepe Master User
INSERT INTO device(id, name, mac_address, latitude, longitude, project_id, tod_id,
                   email_owner, activated)
SELECT nextval('device_seq'), v.nome, v.mac, 38.3817, 38.3611, p.id, t.id,
       :'email_proprietario', true
FROM project p, type_of_device t,
     (VALUES ('Arslantepe DFCC', 'A0DD6C84DFCC'),
             ('Arslantepe E714', '10061CECE714')) AS v(nome, mac)
WHERE p.name = 'VOLCANO' AND t.name = 'ArslantepeNode';

-- Notifica del rischio chimico nel gruppo Telegram di VOLCANO: al massimo una ogni 60 minuti.
-- Per i dispositivi ArslantepeNode e' l'unica notifica (alerts.prediction-only-device-types).
INSERT INTO alert_config_signal(id, project_id, signal_key, trigger_value, interval_min)
SELECT nextval('alert_config_signal_seq'), p.id, 'chemical_risk_alarm', 1, 60
FROM project p WHERE p.name = 'VOLCANO'
ON CONFLICT DO NOTHING;

COMMIT;

SELECT d.name, d.mac_address, d.activated, d.email_owner, t.name AS tipo
FROM device d JOIN project p ON p.id = d.project_id JOIN type_of_device t ON t.id = d.tod_id
WHERE p.name = 'VOLCANO' AND t.name = 'ArslantepeNode';
