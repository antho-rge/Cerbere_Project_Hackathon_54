import re
from dataclasses import dataclass

from identifier.catalogue import constructeur_de_mac, fiches
from identifier.observation import Observation, mac_est_aleatoire, normaliser_oui, normaliser_uuid

POIDS_TRANSPORT_REMOTE_ID = 0.9
POIDS_ELEMENT_VENDEUR = 0.85
POIDS_SSID = 0.6
POIDS_UUID_BLE = 0.6
POIDS_OUI = 0.45
POIDS_BANDE = 0.1
POIDS_LARGEUR = 0.2
POIDS_FORME = 0.15
POIDS_CADENCE = 0.15
POIDS_DUREE = 0.1
PLAFOND_SPECTRE_SEUL = 0.6
TOLERANCE_LARGEUR = 0.2
SEUIL_AFFICHAGE = 0.05
ECART_INDISCERNABLE = 0.05


RANG_STATUT = {"actuel": 0, "ancien": 1, "abandonné": 2}
RANG_CONFIANCE = {"haute": 0, "moyenne": 1, "basse": 2}


@dataclass(frozen=True)
class Candidat:
    id: str
    nom: str
    confiance: float
    niveau: str
    raisons: tuple[str, ...]
    priorite: tuple[int, int] = (0, 0)

    def vers_dict(self) -> dict:
        return {"id": self.id, "nom": self.nom, "confiance": round(self.confiance, 2), "niveau": self.niveau, "raisons": list(self.raisons)}


@dataclass(frozen=True)
class Indice:
    poids: float
    raison: str
    radio: bool = False


def niveau(confiance: float) -> str:
    if confiance >= 0.8:
        return "haute"
    if confiance >= 0.5:
        return "moyenne"
    return "basse"


def combiner(poids: list[float]) -> float:
    reste = 1.0
    for valeur in poids:
        reste *= 1.0 - valeur
    return 1.0 - reste


def dans(valeur: float, intervalle: list[float] | None, tolerance: float = 0.0) -> bool:
    if intervalle is None:
        return False
    bas, haut = intervalle
    return bas * (1 - tolerance) <= valeur <= haut * (1 + tolerance)


def indices_radio(observation: Observation, signature: dict) -> list[Indice]:
    indices: list[Indice] = []
    if observation.freq_mhz is not None:
        if not any(dans(observation.freq_mhz, bande) for bande in signature["bandesMHz"]):
            return []
        indices.append(Indice(POIDS_BANDE, f"{observation.freq_mhz:g} MHz dans la bande ({signature['role']})", True))
    if observation.largeur_mhz is not None:
        if not dans(observation.largeur_mhz, signature["largeurMHz"], TOLERANCE_LARGEUR):
            return []
        bas, haut = signature["largeurMHz"]
        indices.append(Indice(POIDS_LARGEUR, f"largeur {observation.largeur_mhz:g} MHz compatible ({bas:g} à {haut:g} MHz)", True))
    if observation.forme is not None and observation.forme == signature["forme"]:
        indices.append(Indice(POIDS_FORME, f"forme {observation.forme}", True))
    if observation.cadence_ms is not None and dans(observation.cadence_ms, signature.get("cadenceMs"), TOLERANCE_LARGEUR):
        indices.append(Indice(POIDS_CADENCE, f"cadence {observation.cadence_ms:g} ms compatible", True))
    if observation.duree_rafale_ms is not None and dans(observation.duree_rafale_ms, signature.get("dureeRafaleMs"), TOLERANCE_LARGEUR):
        indices.append(Indice(POIDS_DUREE, f"rafale de {observation.duree_rafale_ms:g} ms compatible", True))
    return indices


def meilleurs_indices_radio(observation: Observation, fiche: dict) -> list[Indice]:
    if not observation.a_mesure_radio():
        return []
    candidats = [indices_radio(observation, signature) for signature in fiche["empreintes"]["sdr"]]
    return max(candidats, key=lambda indices: combiner([indice.poids for indice in indices]), default=[])


def indices_wifi_ble(observation: Observation, fiche: dict) -> list[Indice]:
    empreintes = fiche["empreintes"]
    indices: list[Indice] = []
    if observation.transport_remote_id and observation.transport_remote_id in empreintes["remoteId"]["transports"]:
        poids = POIDS_TRANSPORT_REMOTE_ID if fiche["famille"] == "remote-id" else POIDS_TRANSPORT_REMOTE_ID / 3
        indices.append(Indice(poids, f"Remote ID reçu en {observation.transport_remote_id}"))
    for element in observation.elements_vendeur:
        if element in empreintes["wifi"]["elementsVendeur"]:
            indices.append(Indice(POIDS_ELEMENT_VENDEUR, f"élément vendeur {element}"))
    if observation.ssid:
        motif = next((motif for motif in empreintes["wifi"]["ssidMotifs"] if re.search(motif, observation.ssid)), None)
        if motif:
            indices.append(Indice(POIDS_SSID, f"SSID « {observation.ssid} » ~ {motif}"))
    if observation.mac and not mac_est_aleatoire(observation.mac) and normaliser_oui(observation.mac) in empreintes["wifi"]["ouis"]:
        indices.append(Indice(POIDS_OUI, f"OUI {normaliser_oui(observation.mac)} ({constructeur_de_mac(observation.mac) or 'constructeur'})"))
    if observation.uuid_ble and normaliser_uuid(observation.uuid_ble) in empreintes["ble"]["uuidsService"]:
        indices.append(Indice(POIDS_UUID_BLE, f"service BLE {observation.uuid_ble}"))
    return indices


def evaluer(observation: Observation, fiche: dict) -> Candidat | None:
    indices = indices_wifi_ble(observation, fiche) + meilleurs_indices_radio(observation, fiche)
    if not indices:
        return None
    confiance = combiner([indice.poids for indice in indices])
    if all(indice.radio for indice in indices):
        confiance = min(confiance, PLAFOND_SPECTRE_SEUL)
    raisons = tuple(indice.raison for indice in indices)
    priorite = (RANG_STATUT[fiche["statut"]["etat"]], RANG_CONFIANCE[fiche["confiance"]])
    return Candidat(fiche["id"], fiche["nom"], confiance, niveau(confiance), raisons, priorite)


def classer(observation: Observation, catalogue: list[dict] | None = None, limite: int = 5) -> list[Candidat]:
    candidats = [candidat for fiche in (catalogue or fiches()) if (candidat := evaluer(observation, fiche))]
    candidats = sorted((c for c in candidats if c.confiance >= SEUIL_AFFICHAGE), key=lambda c: (-round(c.confiance, 3), c.priorite, c.id))
    return candidats[:limite]


def avertissements(observation: Observation, candidats: list[Candidat]) -> list[str]:
    messages = []
    if observation.mac and mac_est_aleatoire(observation.mac):
        messages.append("Adresse MAC aléatoire (bit « administrée localement ») : OUI ignoré.")
    elif observation.mac and constructeur_de_mac(observation.mac):
        messages.append(f"Constructeur de l'adresse MAC : {constructeur_de_mac(observation.mac)}.")
    if len(candidats) >= 2 and candidats[0].confiance - candidats[1].confiance < ECART_INDISCERNABLE:
        messages.append(f"{candidats[0].id} et {candidats[1].id} sont indiscernables avec cette observation.")
    if candidats and observation.a_mesure_radio() and candidats[0].confiance <= PLAFOND_SPECTRE_SEUL and not observation.mac and not observation.ssid:
        messages.append("Classement au spectre seul : famille probable, pas un modèle. Confirmer par Wi-Fi, Remote ID ou DroneID.")
    if not candidats:
        messages.append("Aucune fiche compatible.")
    return messages
