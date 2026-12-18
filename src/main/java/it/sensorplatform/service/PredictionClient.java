package it.sensorplatform.service;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.time.Instant;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.stream.Collectors;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import it.sensorplatform.model.Device;

/**
 * Client del servizio di previsione del rischio chimico (servizio_previsione/).
 *
 * Per i tipi di dispositivo abilitati (prediction.device-types, default ArslantepeNode:
 * il modello e' addestrato solo sui dati di Arslantepe, che stanno nel progetto VOLCANO
 * insieme ad altri dispositivi) invia CO2 e
 * umidita' di ogni misura al servizio e ne riceve la probabilita' di un episodio
 * critico entro 1-2 ore. Se il servizio non e' configurato, non risponde o non ha
 * ancora abbastanza storia, restituisce Optional.empty(): la misura viene comunque
 * salvata, senza il segnale derivato.
 */
@Service
public class PredictionClient {

    public record Prediction(double probability, double threshold, boolean alarm,
            String level, String modelVersion) {
    }

    static final String KEY_CO2 = "co2concentration_ppm";
    static final String KEY_HUMIDITY = "humidity_percent";

    private final String url;
    private final Set<String> deviceTypes;
    private final HttpClient http = HttpClient.newBuilder()
            .connectTimeout(Duration.ofSeconds(2)).build();
    private final ObjectMapper json = new ObjectMapper();

    public PredictionClient(@Value("${prediction.url:}") String url,
            @Value("${prediction.device-types:ArslantepeNode}") String deviceTypes) {
        this.url = url == null ? "" : url.trim();
        this.deviceTypes = Arrays.stream(deviceTypes.split(","))
                .map(s -> s.trim().toUpperCase(Locale.ROOT))
                .filter(s -> !s.isEmpty())
                .collect(Collectors.toSet());
    }

    public boolean isEnabledFor(Device device) {
        return !url.isEmpty() && device != null && device.getTod() != null
                && device.getTod().getName() != null
                && deviceTypes.contains(device.getTod().getName().trim().toUpperCase(Locale.ROOT));
    }

    public Optional<Prediction> predict(Device device, String deviceId, Instant ts, Map<String, Object> metrics) {
        if (!isEnabledFor(device) || metrics == null
                || !metrics.containsKey(KEY_CO2) || !metrics.containsKey(KEY_HUMIDITY)) {
            return Optional.empty();
        }
        try {
            Map<String, Object> misure = new LinkedHashMap<>();
            misure.put(KEY_CO2, metrics.get(KEY_CO2));
            misure.put(KEY_HUMIDITY, metrics.get(KEY_HUMIDITY));
            Map<String, Object> body = new LinkedHashMap<>();
            body.put("dispositivo", deviceId);
            body.put("timestamp", ts.toString());
            body.put("misure", misure);

            HttpRequest request = HttpRequest.newBuilder(URI.create(url + "/previsione"))
                    .timeout(Duration.ofSeconds(3))
                    .header("Content-Type", "application/json")
                    .POST(HttpRequest.BodyPublishers.ofString(json.writeValueAsString(body)))
                    .build();
            HttpResponse<String> response = http.send(request, HttpResponse.BodyHandlers.ofString());
            if (response.statusCode() != 200) {
                System.out.println("PredictionClient - HTTP " + response.statusCode() + ": " + response.body());
                return Optional.empty();
            }
            JsonNode r = json.readTree(response.body());
            if (!r.path("pronto").asBoolean(false)) {
                return Optional.empty();   // storia ancora insufficiente: normale nella prima ora
            }
            return Optional.of(new Prediction(
                    r.path("probabilita").asDouble(),
                    r.path("soglia").asDouble(),
                    r.path("allarme").asBoolean(false),
                    r.path("livello").asText(""),
                    r.path("versione_modello").asText("")));
        } catch (Exception e) {
            // il servizio di previsione non deve mai bloccare la ricezione delle misure
            System.out.println("PredictionClient - servizio non raggiungibile: " + e.getMessage());
            return Optional.empty();
        }
    }
}
