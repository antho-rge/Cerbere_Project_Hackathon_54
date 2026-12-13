from __future__ import annotations

import argparse
import socket
import struct
import threading

from noeud.config import Config, ScenarioSynthetique
from noeud.dsp import encoder_cu8
from noeud.sources import CommandeRtlTcp, SourceSynthetique

TUNER_R820T = 5
NOMBRE_GAINS_R820T = 29
ECHANTILLONS_PAR_ENVOI = 16_384
TAILLE_COMMANDE = 5


class FauxRtlTcp:
    def __init__(self, config: Config) -> None:
        self.source = SourceSynthetique(config)
        self.commandes_recues: list[tuple[int, int]] = []

    def servir_un_client(self, client: socket.socket) -> None:
        client.sendall(b"RTL0" + struct.pack(">II", TUNER_R820T, NOMBRE_GAINS_R820T))
        arret = threading.Event()
        threading.Thread(target=self._lire_commandes, args=(client, arret), daemon=True).start()
        try:
            while not arret.is_set():
                client.sendall(encoder_cu8(self.source.lire(ECHANTILLONS_PAR_ENVOI)))
        except OSError:
            pass
        finally:
            arret.set()
            client.close()

    def _lire_commandes(self, client: socket.socket, arret: threading.Event) -> None:
        tampon = b""
        while not arret.is_set():
            try:
                morceau = client.recv(64)
            except OSError:
                break
            if not morceau:
                break
            tampon += morceau
            while len(tampon) >= TAILLE_COMMANDE:
                commande, valeur = struct.unpack(">BI", tampon[:TAILLE_COMMANDE])
                tampon = tampon[TAILLE_COMMANDE:]
                self._appliquer(commande, valeur)
        arret.set()

    def _appliquer(self, commande: int, valeur: int) -> None:
        self.commandes_recues.append((commande, valeur))
        if commande == CommandeRtlTcp.FREQUENCE:
            self.source.accorder(float(valeur))


def principal() -> None:
    analyseur = argparse.ArgumentParser(description="Faux serveur rtl_tcp qui diffuse le monde synthétique")
    analyseur.add_argument("--hote", default="127.0.0.1")
    analyseur.add_argument("--port", type=int, default=1234)
    analyseur.add_argument("--scenario", default=ScenarioSynthetique.ELRS.value,
                           choices=[s.value for s in ScenarioSynthetique])
    analyseur.add_argument("--graine", type=int, default=1)
    options = analyseur.parse_args()
    config = Config(scenario=ScenarioSynthetique(options.scenario), graine=options.graine)
    with socket.create_server((options.hote, options.port)) as serveur:
        print(f"faux rtl_tcp sur {options.hote}:{options.port}")
        while True:
            client, adresse = serveur.accept()
            print(f"client {adresse}")
            FauxRtlTcp(config).servir_un_client(client)


if __name__ == "__main__":
    principal()
