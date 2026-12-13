import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
GABARIT = (RACINE / "_gabarit.html").read_text(encoding="utf-8")
STYLE_COMMUN = GABARIT.split("<style>", 1)[1].split("</style>", 1)[0]
ENTETE = GABARIT.split("<title>", 1)[0]
POLICES = GABARIT.split("</title>", 1)[1].split("<style>", 1)[0]


def assembler(source: Path, cible: Path) -> None:
    brut = source.read_text(encoding="utf-8")
    titre, reste = brut.split("\n", 1)
    style_local, corps = reste.split("\n===CORPS===\n", 1)
    page = (
        f"{ENTETE}<title>{titre.strip()}</title>{POLICES}<style>{STYLE_COMMUN}{style_local}</style>\n"
        f"</head>\n<body>\n{corps}\n</body>\n</html>\n"
    )
    cible.parent.mkdir(parents=True, exist_ok=True)
    cible.write_text(page, encoding="utf-8")
    print(f"{cible} : {len(page.encode('utf-8')) // 1024} Ko")


if __name__ == "__main__":
    assembler(Path(sys.argv[1]), Path(sys.argv[2]))
