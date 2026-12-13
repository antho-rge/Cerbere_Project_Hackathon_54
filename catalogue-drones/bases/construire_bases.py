from __future__ import annotations

import csv
import json
import re
import sqlite3
import sys
from collections import defaultdict
from contextlib import closing
from datetime import date
from pathlib import Path

BASES_DIR = Path(__file__).resolve().parent
SOURCES_DIR = BASES_DIR / "sources"
KISMET_RULES = SOURCES_DIR / "kismet_uav.conf"
FAA_SERIALS = SOURCES_DIR / "faa_drone_serials.db"
OUI_EXTRACT = SOURCES_DIR / "oui_constructeurs_drones.csv"

KISMET_URL = "https://github.com/kismetwireless/kismet/blob/master/conf/kismet_uav.conf"
FAA_URL = "https://github.com/jlrjr/faa-rid-lookup"
OUI_URL = "https://github.com/ringmast4r/OUI-Master-Database"

MIN_SERIAL_PREFIX = 5
DRONE_MAKERS = re.compile(
    r"\b(dji|parrot|autel|skydio|yuneec|hubsan|holy ?stone|syma|fimi|zero zero|ehang|walkera|3d ?robotics|potensic|ryze"
    r"|powervision|teal drones|uav|unmanned|drone|quantum-systems|wingtra|sensefly|flyability|delair|insitu|aerovironment"
    r"|zipline|xag|freefly|inspired flight|betafpv|caddx|geprc|iflight|happymodel|radiomaster|tbs|cubepilot|holybro"
    r"|auterion|doodle labs|silvus|microhard|aeryon|gdu|ruko|eachine|jjrc|attop|propel|sky viper)\b",
    re.IGNORECASE,
)
RULE = re.compile(r"^uav\.match=(?P<id>[^:]+):(?P<fields>.*)$")
FIELD = re.compile(r'(\w+)=(?:"([^"]*)"|([^,]*))')


def common_prefix(texts: list[str]) -> str:
    shortest, longest = min(texts), max(texts)
    length = next((index for index, (left, right) in enumerate(zip(shortest, longest)) if left != right), len(shortest))
    return shortest[:length]


def kismet_rules(path: Path) -> list[dict]:
    rules = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = RULE.match(line.strip())
        if not match:
            continue
        fields = {key: quoted or bare for key, quoted, bare in FIELD.findall(match["fields"])}
        mac, _, mask = fields.get("mac", "").partition("/")
        prefix_octets = mask.upper().split(":").count("FF") if mask else 6
        rules.append({
            "id": match["id"],
            "constructeur": fields.get("name"),
            "modele": fields.get("model"),
            "ssidRegex": fields.get("ssid"),
            "prefixeMac": ":".join(mac.upper().split(":")[:prefix_octets]) or None,
        })
    return rules


def filter_master_oui(master_csv: Path, extract: Path) -> None:
    with master_csv.open(newline="", encoding="utf-8", errors="replace") as source, extract.open("w", newline="", encoding="utf-8") as target:
        reader = csv.DictReader(source)
        writer = csv.DictWriter(target, fieldnames=["oui", "manufacturer", "registry", "registered_date", "status"])
        writer.writeheader()
        for row in reader:
            if DRONE_MAKERS.search(row["manufacturer"]):
                writer.writerow({name: row[name] for name in writer.fieldnames})


def oui_prefixes(extract: Path, rules: list[dict]) -> list[dict]:
    prefixes = {}
    with extract.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            prefixes[row["oui"].upper()] = {
                "prefixe": row["oui"].upper(),
                "constructeur": row["manufacturer"],
                "registre": row["registry"],
                "enregistreLe": row["registered_date"] or None,
                "fiabilite": "constructeur de drones",
            }
    for rule in rules:
        prefix = rule["prefixeMac"]
        if prefix and prefix not in prefixes:
            prefixes[prefix] = {
                "prefixe": prefix,
                "constructeur": rule["constructeur"],
                "registre": "Kismet",
                "enregistreLe": None,
                "fiabilite": "puce Wi-Fi générique : ne vaut qu'avec le nom de réseau de la même règle",
            }
    return sorted(prefixes.values(), key=lambda entry: (entry["constructeur"] or "", entry["prefixe"]))


def serial_prefixes(database: Path) -> list[dict]:
    grouped: dict[tuple[str, str], set[str]] = defaultdict(set)
    exact: dict[tuple[str, str], list[str]] = defaultdict(list)
    with closing(sqlite3.connect(f"file:{database}?mode=ro", uri=True)) as connection:
        for start, end, make, model in connection.execute("select serial_start, serial_end, make, model from serial_ranges where deleted = 0"):
            grouped[(make, model)].add(common_prefix([start, end]))
        for serial, make, model in connection.execute("select serial_number, make, model from exact_serials where deleted = 0"):
            exact[(make, model)].append(serial)
    for key, serials in exact.items():
        grouped[key].add(common_prefix(serials))
    entries = [
        {"prefixe": prefix, "codeConstructeur": prefix[:4], "constructeur": make, "modele": model}
        for (make, model), prefixes in grouped.items()
        for prefix in prefixes
        if len(prefix) >= MIN_SERIAL_PREFIX
    ]
    return sorted(entries, key=lambda entry: (entry["constructeur"] or "", entry["prefixe"]))


def write(name: str, source: str, entries: list[dict]) -> None:
    payload = {"source": source, "extraitLe": date.today().isoformat(), "nombre": len(entries), "entrees": entries}
    (BASES_DIR / name).write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{name} : {len(entries)} entrées")


def main(arguments: list[str]) -> None:
    if arguments:
        filter_master_oui(Path(arguments[0]), OUI_EXTRACT)
    rules = kismet_rules(KISMET_RULES)
    write("drones-ssid.json", KISMET_URL, rules)
    write("drones-oui.json", f"{OUI_URL} et {KISMET_URL}", oui_prefixes(OUI_EXTRACT, rules))
    write("drones-series-remote-id.json", FAA_URL, serial_prefixes(FAA_SERIALS))


if __name__ == "__main__":
    main(sys.argv[1:])
