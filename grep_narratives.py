import requests, time
from bs4 import BeautifulSoup

# pip install beautifulsoup4

BASE = "https://simplifier.net/guide/digitalepatientenrechnung-implementierungsleitfaden/Startseite"
SEITEN = [
    "?version=1.0.6",
    "/Über-diese-Spezifikation/Zweckbestimmung?version=1.0.6",
    "/Über-diese-Spezifikation/Use-Cases?version=1.0.6",
    "/Über-diese-Spezifikation/Akteure-und-Interaktionen?version=1.0.6",
    "/Über-diese-Spezifikation/Begriffsdefinitionen?version=1.0.6",
    "/Szenarien/RE-PS-als-Akteur?version=1.0.6",
    "/Szenarien/DiPag-FdV-als-Akteur?version=1.0.6",
    "/Szenarien/ITSys-KTR-als-Akteur?version=1.0.6",
]

guide_texte = []
for pfad in SEITEN:
    url = BASE + pfad
    r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"})
    soup = BeautifulSoup(r.text, "html.parser")
    
    # Hauptinhalt extrahieren (Navigation entfernen)
    for nav in soup.find_all(["nav", "header", "footer"]):
        nav.decompose()
    
    hauptinhalt = soup.find("main") or soup.find("article") or soup.body
    text = hauptinhalt.get_text(separator="\n", strip=True) if hauptinhalt else ""
    
    guide_texte.append(f"## Seite: {url}\n\n{text[:5000]}")  # max 5000 Zeichen pro Seite
    print(f"  ✓ {pfad[:50]}: {len(text)} Zeichen")
    time.sleep(2)  # höfliches Crawling

with open("fhir_guide_narrativ.txt", "w", encoding="utf-8") as f:
    f.write("\n\n---\n\n".join(guide_texte))