from dataclasses import dataclass, field

TRANSPORTS_REMOTE_ID = ("ble4", "ble5-lr", "wifi-beacon", "wifi-nan", "fr-signalement")
ALIAS_TRANSPORTS = {"ble": "ble4", "bt4": "ble4", "ble-legacy": "ble4", "ble5": "ble5-lr", "bt5": "ble5-lr", "ble-lr": "ble5-lr",
                    "beacon": "wifi-beacon", "wifi": "wifi-beacon", "nan": "wifi-nan", "dji-wifi": None}


@dataclass(frozen=True)
class Observation:
    freq_mhz: float | None = None
    largeur_mhz: float | None = None
    cadence_ms: float | None = None
    duree_rafale_ms: float | None = None
    forme: str | None = None
    mac: str | None = None
    ssid: str | None = None
    elements_vendeur: tuple[str, ...] = field(default_factory=tuple)
    transport_remote_id: str | None = None
    uuid_ble: str | None = None

    def est_vide(self) -> bool:
        return all(valeur in (None, ()) for valeur in vars(self).values())

    def a_mesure_radio(self) -> bool:
        return any(valeur is not None for valeur in (self.freq_mhz, self.largeur_mhz, self.cadence_ms, self.duree_rafale_ms, self.forme))


def normaliser_oui(texte: str) -> str:
    chiffres = "".join(caractere for caractere in texte if caractere.isalnum()).upper()
    return ":".join(chiffres[index:index + 2] for index in range(0, 6, 2))


def normaliser_transport(transport: str | None) -> str | None:
    if transport is None:
        return None
    transport = transport.lower()
    return transport if transport in TRANSPORTS_REMOTE_ID else ALIAS_TRANSPORTS.get(transport)


def normaliser_uuid(uuid: str) -> str:
    chiffres = uuid.lower().removeprefix("0x").replace("-", "")
    return "0x" + chiffres.upper()


def mac_est_aleatoire(mac: str) -> bool:
    premier_octet = int(normaliser_oui(mac)[:2], 16)
    return bool(premier_octet & 0x02)


def observation_depuis_detection(message: dict) -> Observation:
    elements = message.get("elementsVendeur") or ()
    transport = message.get("transport") if message.get("source") == "remoteid" else None
    if message.get("transport") == "dji-wifi":
        elements = (*elements, "26:37:12")
    return Observation(
        freq_mhz=message["freqHz"] / 1e6 if message.get("freqHz") else None,
        largeur_mhz=message["bwHz"] / 1e6 if message.get("bwHz") else None,
        cadence_ms=message.get("cadenceMs"),
        duree_rafale_ms=message.get("dureeRafaleMs"),
        forme=message.get("forme"),
        mac=message.get("mac"),
        ssid=message.get("ssid"),
        elements_vendeur=tuple(normaliser_oui(element) for element in elements),
        transport_remote_id=normaliser_transport(transport),
    )
