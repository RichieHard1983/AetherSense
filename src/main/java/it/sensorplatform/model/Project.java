package it.sensorplatform.model;

import java.util.List;
import java.util.Objects;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.JoinColumn;
import jakarta.persistence.OneToMany;

@Entity
public class Project {
	@Id
	@GeneratedValue(strategy = GenerationType.AUTO)
	private Long id;

	@Column(nullable = false)
	private String name;

	@OneToMany
	@JoinColumn(name = "group_id")
	private List<Group> groups;

	@OneToMany
	private List<TypeOfDevice> tods;

	public Long getId() {
		return id;
	}

	public void setId(Long id) {
		this.id = id;
	}

	public String getName() {
		return name;
	}

	public void setName(String name) {
		this.name = name;
	}

	public List<Group> getGroups() {
		return groups;
	}

	public void setGroups(List<Group> groups) {
		this.groups = groups;
	}

	public List<TypeOfDevice> getTods() {
		return tods;
	}

	public void setTods(List<TypeOfDevice> tods) {
		this.tods = tods;
	}

	@Override
	public int hashCode() {
		return Objects.hash(id);
	}

	@Override
	public boolean equals(Object obj) {
		if (this == obj)
			return true;
		if (obj == null)
			return false;
		if (getClass() != obj.getClass())
			return false;
		Project other = (Project) obj;
		return Objects.equals(id, other.id);
	}

	@Column(name = "api_key_hash", length = 64)
	private String apiKeyHash;

	public String getApiKeyHash() {
		return apiKeyHash;
	}

	public void setApiKeyHash(String apiKeyHash) {
		this.apiKeyHash = apiKeyHash;
	}

	/**
	 * Identificativo grafico del progetto: decide quali fogli di stile e quali
	 * etichette usano le pagine. Sostituisce le condizioni sull'id che erano
	 * scritte a mano nei template, cosi' un progetto nuovo non richiede
	 * modifiche al codice.
	 *
	 * Se non e' valorizzato viene ricavato dal nome del progetto, mantenendo il
	 * comportamento dei progetti gia' esistenti (LTRAD -> ltrad, FIRE -> fire,
	 * VOLCANO -> volcano).
	 */
	@Column(name = "theme", length = 32)
	private String theme;

	/** Forma minuscola, per i nomi tipo ltradGroups.css */
	public String getTheme() {
		if (theme != null && !theme.isBlank()) {
			return theme;
		}
		return name != null ? name.toLowerCase() : "default";
	}

	/** Forma con l'iniziale maiuscola, per i nomi tipo manageGroupsLtrad.css */
	public String getThemeCapitalized() {
		String t = getTheme();
		return t.isEmpty() ? t : Character.toUpperCase(t.charAt(0)) + t.substring(1);
	}

	public void setTheme(String theme) {
		this.theme = theme;
	}

	/**
	 * Come si chiama l'identificativo dei dispositivi di questo progetto nelle
	 * tabelle: i progetti su rete LoRaWAN usano il DevEUI, quelli su rete
	 * cellulare il MAC address. Prima era una condizione sull'id scritta nei
	 * template.
	 */
	@Column(name = "device_id_label", length = 32)
	private String deviceIdLabel;

	public String getDeviceIdLabel() {
		return (deviceIdLabel != null && !deviceIdLabel.isBlank()) ? deviceIdLabel : "DevEUI";
	}

	public void setDeviceIdLabel(String deviceIdLabel) {
		this.deviceIdLabel = deviceIdLabel;
	}

	/**
	 * Se true, POST /api/packets rifiuta i pacchetti del progetto privi di firma HMAC.
	 * I progetti esistenti restano a false (firmware non ancora aggiornato); i nuovi lo
	 * attivano da subito. Colonna nullable: le righe esistenti valgono false.
	 */
	@Column(name = "hmac_required")
	private Boolean hmacRequired;

	public boolean isHmacRequired() {
		return Boolean.TRUE.equals(hmacRequired);
	}

	public void setHmacRequired(Boolean hmacRequired) {
		this.hmacRequired = hmacRequired;
	}
}
