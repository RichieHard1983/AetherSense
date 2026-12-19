# Installazione di Arslantepe sul server (ramo archeologico/alice)

Ogni passo si fa e si controlla prima di passare al successivo. Nessuna password o chiave
va scritta in questo file, nel repository o in chat.

## 0. Copia di sicurezza
    sudo -u postgres pg_dump -Fc DataStreamDB > ~/backup_prima_arslantepe_$(date +%F).dump
    ls -lh ~/backup_prima_arslantepe_*.dump         # deve pesare piu' di zero

## 1. Nuova versione della piattaforma
    cd ~/AetherSense && git fetch origin
    git status                                       # nessuna modifica locale in sospeso
    git checkout archeologico/alice && git pull
    systemctl stop aethersense && ./mvnw package -DskipTests && systemctl start aethersense
    journalctl -u aethersense -f --no-pager          # attendere "Started SensorPlatformApplication"
Controllo: LTRAD, FIRE e VOLCANO si aprono come prima (Hibernate aggiunge da solo le colonne
theme, device_id_label e hmac_required alla tabella project).

## 2. Servizio di previsione
    # il server ha Python 3.10: si usa il modello risalvato con scikit-learn 1.7.2
    # (modello_chimico_sklearn172.joblib, probabilita' identiche all'originale)
    apt-get install -y python3.10-venv               # solo se "python3 -m venv" da' errore
    cd ~/AetherSense/servizio_previsione
    python3 -m venv .venv && .venv/bin/pip install pandas scikit-learn==1.7.2 joblib
    sudo cp ../deploy/servizio-previsione.service /etc/systemd/system/
    sudo systemctl daemon-reload && sudo systemctl enable --now servizio-previsione
    curl -s http://127.0.0.1:8091/salute             # deve rispondere "stato": "ok"
Poi in /etc/aethersense/secrets.env aggiungere la riga
    PREDICTION_URL=http://127.0.0.1:8091
e riavviare la piattaforma: `systemctl restart aethersense`.

## 3. Utente e dispositivi
1. Dalla piattaforma, come amministratore di VOLCANO, creare l'utente "Arslantepe Master User"
   e annotarne l'email.
2. Registrare tipo di dispositivo e dispositivi:

        sudo -u postgres psql DataStreamDB -v email_proprietario='<email>' \
             -f deploy/arslantepe_installa.sql

## 4. Chiave di VOLCANO per il ponte
Prima di rigenerarla verificare che nessun dispositivo la usi: se negli ultimi giorni non
ci sono pacchetti VOLCANO accettati, nessuno la sta usando.

    journalctl -u aethersense --since "7 days ago" | grep -c "processing result: DATA"
    journalctl -u aethersense --since "7 days ago" | grep -c "invalid API key for project VOLCANO"

Solo se nessuno la usa: generarla da superamministratore con
`POST /api/admin/api-keys/101/generate` (la chiave compare una volta sola) e inserirla nelle
proprieta' dello script del ponte (AETHERSENSE_API_KEY), insieme a
AETHERSENSE_URL = https://sensors.joinyourteam.it/api/packets.

## 5. Ponte e storico
Nello script del ponte: eseguire `inizializza`, poi `installaAttivatore`. Lo storico si
carica con `scripts/carica_storico_heritage.py --url https://sensors.joinyourteam.it/api/packets
--progetto 101 --pausa 0.5 --file-chiave <file>`.

## 6. Notifiche
Nel gruppo Telegram di VOLCANO arriva solo l'allarme del rischio chimico dei dispositivi di
Arslantepe (soglia stagionale), al massimo uno ogni 60 minuti.

## Tornare indietro
    systemctl stop aethersense
    # solo se serve ripristinare la base dati com'era prima:
    sudo -u postgres pg_restore --clean --if-exists -d DataStreamDB ~/backup_prima_arslantepe_<data>.dump
    git checkout <ramo precedente> && ./mvnw package -DskipTests && systemctl start aethersense
