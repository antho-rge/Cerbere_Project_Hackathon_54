import ctypes
import sys
import time
from pathlib import Path

IQSOD_FILE_SIQ = 2
IQSODT_INT16 = 2
IQSSDFN_SUFFIX_NONE = -2


def load_library() -> ctypes.CDLL:
    candidates = ["RSA_API.dll"] if sys.platform.startswith("win") else ["libRSA_API.so", "/usr/local/lib/libRSA_API.so", "/opt/tekRSA/lib/libRSA_API.so"]
    for name in candidates:
        try:
            return ctypes.cdll.LoadLibrary(name)
        except OSError:
            continue
    raise RuntimeError("RSA API introuvable : installer l'API Tektronix RSA (Windows ou Linux x86_64)")


def check(status: int, step: str) -> None:
    if status != 0:
        raise RuntimeError(f"RSA API, erreur {status} à l'étape {step}")


def capture_siq(center_hz: float, bandwidth_hz: float, duration_ms: int, filename_base: str, reference_level_dbm: float = -20.0, external_reference: bool = False) -> Path:
    rsa = load_library()
    found = ctypes.c_int(0)
    ids = (ctypes.c_int * 10)()
    serials = ((ctypes.c_char * 8) * 10)()
    types = ((ctypes.c_char * 8) * 10)()
    check(rsa.DEVICE_Search(ctypes.byref(found), ids, serials, types), "recherche")
    if found.value < 1:
        raise RuntimeError("aucun RSA306B détecté")
    check(rsa.DEVICE_Connect(ids[0]), "connexion")
    try:
        check(rsa.CONFIG_Preset(), "préréglage")
        check(rsa.CONFIG_SetCenterFreq(ctypes.c_double(center_hz)), "fréquence")
        check(rsa.CONFIG_SetReferenceLevel(ctypes.c_double(reference_level_dbm)), "niveau de référence")
        if external_reference:
            check(rsa.CONFIG_SetExternalRefEnable(ctypes.c_bool(True)), "référence externe 10 MHz")
        check(rsa.IQSTREAM_SetAcqBandwidth(ctypes.c_double(bandwidth_hz)), "bande")
        check(rsa.IQSTREAM_SetOutputConfiguration(IQSOD_FILE_SIQ, IQSODT_INT16), "sortie SIQ")
        check(rsa.IQSTREAM_SetDiskFilenameBase(filename_base.encode()), "nom de fichier")
        check(rsa.IQSTREAM_SetDiskFilenameSuffix(IQSSDFN_SUFFIX_NONE), "suffixe")
        check(rsa.IQSTREAM_SetDiskFileLength(int(duration_ms)), "durée")
        actual_bw = ctypes.c_double(0)
        actual_rate = ctypes.c_double(0)
        check(rsa.IQSTREAM_GetAcqParameters(ctypes.byref(actual_bw), ctypes.byref(actual_rate)), "paramètres")
        print(f"bande réelle {actual_bw.value / 1e6:.3f} MHz, échantillonnage {actual_rate.value / 1e6:.3f} Méch/s")
        check(rsa.DEVICE_Run(), "démarrage")
        check(rsa.IQSTREAM_Start(), "flux IQ")
        complete = ctypes.c_bool(False)
        writing = ctypes.c_bool(False)
        while not complete.value:
            time.sleep(0.05)
            check(rsa.IQSTREAM_GetDiskFileWriteStatus(ctypes.byref(complete), ctypes.byref(writing)), "écriture")
        rsa.IQSTREAM_Stop()
        rsa.DEVICE_Stop()
    finally:
        rsa.DEVICE_Disconnect()
    return Path(filename_base + ".siq")
