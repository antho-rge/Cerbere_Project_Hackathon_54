from __future__ import annotations

import json
import re
from pathlib import Path

BASES_DIR = Path(__file__).resolve().parent
POCS_DIR = BASES_DIR.parent.parent
SERVER_DIR = POCS_DIR / "app-tactique" / "src" / "server" / "drones" / "bases"
KOTLIN_FILE = (POCS_DIR / "agent-telephone" / "android" / "coeur" / "src" / "main" / "kotlin" / "fr" / "hackathon54"
               / "coeur" / "DroneBases.kt")

RULES_NOT_DRONES = {"dji_osmo"}
MAKERS_NOT_DRONES = re.compile(r"osmo", re.IGNORECASE)
GENERIC_CHIP_REGISTRY = "Kismet"
MAKER_SUFFIXES = re.compile(
    r"[\s,，.]*\b(co\.?，?,?\s*ltd\.?|ltd\.?|inc\.?|gmbh|s\.r\.l\.|pty ltd|technology co\.?|technology company limited"
    r"|international（china）co\.，ltd|tech inc\.?|ent\. co\., ltd\.?|systems inc\.?|technologies inc)\s*$",
    re.IGNORECASE,
)


def entries(name: str) -> list[dict]:
    return json.loads((BASES_DIR / name).read_text(encoding="utf-8"))["entrees"]


def hex_prefix(prefix: str) -> str:
    return prefix.replace(":", "").lower()


def short_maker(maker: str) -> str:
    shortened = MAKER_SUFFIXES.sub("", maker).strip(" ,，.")
    return shortened or maker


def network_rules() -> list[dict]:
    return [
        {"id": rule["id"], "vendor": rule["constructeur"], "model": rule["modele"], "ssidPattern": rule["ssidRegex"],
         "macPrefix": hex_prefix(rule["prefixeMac"]) if rule["prefixeMac"] else None}
        for rule in entries("drones-ssid.json")
        if rule["id"] not in RULES_NOT_DRONES and rule["ssidRegex"]
    ]


def maker_prefixes() -> list[dict]:
    return [
        {"prefix": hex_prefix(entry["prefixe"]), "vendor": short_maker(entry["constructeur"])}
        for entry in entries("drones-oui.json")
        if entry["registre"] != GENERIC_CHIP_REGISTRY and not MAKERS_NOT_DRONES.search(entry["constructeur"])
    ]


def serial_prefixes() -> list[dict]:
    return [
        {"prefix": entry["prefixe"].upper(), "makerCode": entry["codeConstructeur"].upper(),
         "vendor": entry["constructeur"], "model": entry["modele"]}
        for entry in entries("drones-series-remote-id.json")
    ]


def write_json(name: str, content: list[dict]) -> None:
    SERVER_DIR.mkdir(parents=True, exist_ok=True)
    (SERVER_DIR / name).write_text(json.dumps(content, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{SERVER_DIR.name}/{name} : {len(content)} entrées")


def kotlin_string(value: str | None) -> str:
    return "null" if value is None else json.dumps(value, ensure_ascii=False).replace("$", "\\$")


def kotlin_source(rules: list[dict], prefixes: list[dict]) -> str:
    rule_lines = [
        f"        NetworkNameRule({kotlin_string(rule['id'])}, {kotlin_string(rule['vendor'])}, "
        f"{kotlin_string(rule['model'])}, {kotlin_string(rule['ssidPattern'])}, {kotlin_string(rule['macPrefix'])}),"
        for rule in rules
    ]
    prefix_lines = [f"        MakerPrefix({kotlin_string(entry['prefix'])}, {kotlin_string(entry['vendor'])}),"
                    for entry in prefixes]
    return "\n".join([
        "package fr.hackathon54.coeur",
        "",
        "object DroneBases {",
        "    val networkNameRules = listOf(",
        *rule_lines,
        "    )",
        "",
        "    val makerPrefixes = listOf(",
        *prefix_lines,
        "    )",
        "}",
        "",
    ])


def main() -> None:
    rules, prefixes = network_rules(), maker_prefixes()
    write_json("reseaux.json", rules)
    write_json("prefixes-mac.json", prefixes)
    write_json("series-remote-id.json", serial_prefixes())
    KOTLIN_FILE.write_text(kotlin_source(rules, prefixes), encoding="utf-8")
    print(f"{KOTLIN_FILE.name} : {len(rules)} règles de nom de réseau, {len(prefixes)} préfixes constructeur")


if __name__ == "__main__":
    main()
