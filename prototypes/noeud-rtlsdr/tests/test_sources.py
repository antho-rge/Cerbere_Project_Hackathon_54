import socket
import threading

import numpy as np

from noeud.config import Config, ScenarioSynthetique, TypeSource
from noeud.dsp import decoder_cs8, decoder_cu8, encoder_cs8, encoder_cu8
from noeud.enregistrer import enregistrer
from noeud.faux_rtl_tcp import FauxRtlTcp
from noeud.sources import CommandeRtlTcp, SourceFichier, SourceRtlTcp


def test_aller_retour_cu8_et_cs8():
    generateur = np.random.default_rng(1)
    signal = ((generateur.uniform(-0.9, 0.9, 1000) + 1j * generateur.uniform(-0.9, 0.9, 1000))).astype(np.complex64)
    assert np.abs(decoder_cu8(encoder_cu8(signal)) - signal).max() < 0.01
    assert np.abs(decoder_cs8(encoder_cs8(signal)) - signal).max() < 0.01


def test_source_fichier_relit_en_boucle(tmp_path):
    chemin = tmp_path / "essai.cu8"
    enregistrer(str(chemin), 0.01, 868e6, 2.4e6, "cu8", ScenarioSynthetique.CALME, 1)
    source = SourceFichier(Config(source=TypeSource.FICHIER, fichier=str(chemin), temps_reel=False))
    assert len(source.lire(30_000)) == 30_000
    assert source.capacites.accordable is False


def test_client_rtl_tcp_contre_faux_serveur():
    serveur = socket.create_server(("127.0.0.1", 0))
    port = serveur.getsockname()[1]
    faux = FauxRtlTcp(Config(scenario=ScenarioSynthetique.ELRS, graine=2, temps_reel=False))
    threading.Thread(target=lambda: faux.servir_un_client(serveur.accept()[0]), daemon=True).start()
    source = SourceRtlTcp(Config(source=TypeSource.RTLTCP, port_rtltcp=port, gain_db=28.0, ppm=-3))
    source.accorder(865_000_000)
    echantillons = source.lire(50_000)
    source.fermer()
    serveur.close()
    assert len(echantillons) == 50_000
    commandes = dict(faux.commandes_recues)
    assert commandes[CommandeRtlTcp.AGC_RTL] == 0
    assert commandes[CommandeRtlTcp.MODE_GAIN] == 1
    assert commandes[CommandeRtlTcp.GAIN] == 280
    assert commandes[CommandeRtlTcp.CORRECTION_PPM] == (-3) & 0xFFFFFFFF
    assert (CommandeRtlTcp.FREQUENCE, 865_000_000) in faux.commandes_recues
