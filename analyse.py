import anthropic
import pymupdf4llm
from dotenv import load_dotenv
from datetime import datetime
import time
import os

# --- Konfiguration: HIER deine Dateinamen eintragen ---
PDF_DATEIEN = [
    "gemF_DiPag_V1.1.1.pdf",   # ← anpassen
    "gemSpec_DiPag_FD_V1.1.1.pdf",   # ← anpassen
]
MODELL = "claude-sonnet-4-6"   # Gutes Preis-Leistungs-Verhältnis
MAX_OUTPUT_TOKEN = 4000
PAUSE_ZWISCHEN_AGENTEN = 65   # Sekunden Pause zwischen Agenten (neue Konten: 30k Token/min)

# --- API-Key laden ---
load_dotenv()
client = anthropic.Anthropic()

# --- Hilfsfunktion: API-Aufruf mit automatischem Retry bei Rate Limit ---
def api_aufruf_mit_retry(system_prompt, user_content, max_versuche=5):
    for versuch in range(1, max_versuche + 1):
        try:
            return client.messages.create(
                model=MODELL,
                max_tokens=MAX_OUTPUT_TOKEN,
                system=system_prompt,
                messages=[{"role": "user", "content": user_content}]
            )
        except anthropic.RateLimitError as e:
            if versuch == max_versuche:
                raise
            wartezeit = 60 * versuch   # 60s, 120s, 180s ...
            print(f"   ⏳ Rate Limit erreicht – warte {wartezeit}s (Versuch {versuch}/{max_versuche})...")
            time.sleep(wartezeit)

# --- Beide PDFs einlesen und zusammenführen ---
print("📄 PDFs werden eingelesen...")
abschnitte = []

for datei in PDF_DATEIEN:
    if not os.path.exists(datei):
        print(f"   ❌ Datei nicht gefunden: {datei}")
        exit(1)
    text = pymupdf4llm.to_markdown(datei)
    abschnitte.append(f"# Dokument: {datei}\n\n{text}")
    print(f"   ✓ {datei}: {len(text):,} Zeichen, ca. {len(text)//4:,} Token")

# Beide Texte mit klarer Trennung zusammenführen
spec_text = "\n\n---DOKUMENTGRENZE---\n\n".join(abschnitte)
print(f"\n   Gesamt: {len(spec_text):,} Zeichen, ca. {len(spec_text)//4:,} Token")

if len(spec_text) // 4 > 180_000:
    print("   ⚠️  Warnung: Sehr viele Token – Analyse könnte teurer werden.")
    print("   Tipp: Prüfe ob beide PDFs wirklich vollständig nötig sind.")

# --- Agenten-Definitionen ---
AGENTEN = [
    {
        "name": "Konsistenzprüfer",
        "emoji": "🔍",
        "aufgabe": """Du bist ein erfahrener Requirements Engineer.
Die Spezifikation besteht aus ZWEI Dokumenten, getrennt durch ---DOKUMENTGRENZE---.
Analysiere beide auf WIDERSPRÜCHE und INKONSISTENZEN – sowohl innerhalb jedes Dokuments
als auch ZWISCHEN den beiden Dokumenten (Dokument-übergreifende Konflikte sind besonders wichtig).

Erstelle eine Tabelle mit diesen Spalten:
| Nr | Dokument(e) | Fundstelle A | Fundstelle B | Widerspruch | Schweregrad (hoch/mittel/niedrig) |

Kennzeichne in der Spalte „Dokument(e)":
- „Dok1" – Widerspruch innerhalb Dokument 1
- „Dok2" – Widerspruch innerhalb Dokument 2
- „Dok1↔Dok2" – Widerspruch zwischen den Dokumenten

Prüfe dabei:
- Widersprüchliche Anforderungen
- Inkonsistente Begriffe (gleicher Begriff, verschiedene Bedeutung)
- Widersprüchliche Mengenangaben oder Zeitangaben
- Widersprüchliche Systemgrenzen

Zitiere immer den genauen Originaltext (max. 1 Satz)."""
    },
    {
        "name": "Lückenfinder",
        "emoji": "❓",
        "aufgabe": """Du bist ein erfahrener Business Analyst.
Die Spezifikation besteht aus ZWEI Dokumenten, getrennt durch ---DOKUMENTGRENZE---.
Analysiere beide auf LÜCKEN und OFFENE ENTSCHEIDUNGEN.
Achte besonders auf Themen, die in einem Dokument angesprochen aber im anderen nicht weitergeführt werden.

Erstelle eine Tabelle:
| Nr | Dokument | Thema | Beschreibung der Lücke | Auswirkung | Empfohlene Klärung |

Prüfe dabei:
- Anforderungen die fehlen (implizite Annahmen)
- Noch nicht getroffene Designentscheidungen
- Unklare Verantwortlichkeiten
- Fehlende Definitionen von Fachbegriffen
- Nicht beschriebene Ausnahmefälle / Fehlerfälle
- Themen die zwischen den Dokumenten „fallen gelassen" werden"""
    },
    {
        "name": "Implementierbarkeits-Analyst",
        "emoji": "⚙️",
        "aufgabe": """Du bist ein erfahrener Software-Architekt.
Die Spezifikation besteht aus ZWEI Dokumenten, getrennt durch ---DOKUMENTGRENZE---.
Analysiere beide auf IMPLEMENTIERBARKEITSRISIKEN.

Erstelle eine Tabelle:
| Nr | Dokument | Anforderung | Risiko | Begründung | Lösungsvorschlag |

Prüfe dabei:
- Technisch schwer umsetzbare Anforderungen
- Fehlende technische Details (Schnittstellen, Protokolle, Formate)
- Widersprüchliche nicht-funktionale Anforderungen (Leistung, Sicherheit)
- Unrealistische Mengengerüste oder Zeitvorgaben
- Fehlende Infrastruktur- oder Plattformangaben
- Anforderungen aus Dok1 die mit Anforderungen aus Dok2 technisch nicht vereinbar sind"""
    },
    {
        "name": "Testbarkeits-Reviewer",
        "emoji": "✅",
        "aufgabe": """Du bist ein erfahrener Testmanager.
Die Spezifikation besteht aus ZWEI Dokumenten, getrennt durch ---DOKUMENTGRENZE---.
Analysiere beide auf NICHT-TESTBARE ANFORDERUNGEN.

Erstelle eine Tabelle:
| Nr | Dokument | Anforderung (Originaltext) | Problem | Verbesserungsvorschlag |

Prüfe dabei:
- Anforderungen ohne messbare Akzeptanzkriterien
- Weichmacher: "soll möglichst", "so schnell wie möglich", "benutzerfreundlich"
- Fehlende Mengen-, Zeit- oder Qualitätsangaben
- Anforderungen die nicht verifizierbar sind
- Fehlende Testdaten oder Testszenarien"""
    },
    {
        "name": "Interpretationsspielraum-Detektor",
        "emoji": "🎯",
        "aufgabe": """Du bist ein erfahrener Requirements Engineer.
Die Spezifikation besteht aus ZWEI Dokumenten, getrennt durch ---DOKUMENTGRENZE---.
Analysiere beide auf MEHRDEUTIGKEITEN und INTERPRETATIONSSPIELRÄUME.

Erstelle eine Tabelle:
| Nr | Dokument | Originaltext | Mögliche Interpretation A | Mögliche Interpretation B | Empfehlung |

Prüfe dabei:
- Ambigue Formulierungen mit mehreren möglichen Bedeutungen
- Undefinierte Fachbegriffe
- Relativangaben ohne Referenzpunkt ("groß", "schnell", "viele")
- "Und/Oder"-Verknüpfungen die unklar sind
- Pronomen ohne klaren Bezug
- Begriffe die in Dok1 und Dok2 unterschiedlich verwendet werden"""
    },
]

# --- Analyse durchführen ---
timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
output_datei = f"analyse_{timestamp}.md"
ergebnisse = []

print(f"\n🚀 Starte Analyse mit {len(AGENTEN)} Agenten...\n")
print(f"   ℹ️  Pause zwischen Agenten: {PAUSE_ZWISCHEN_AGENTEN}s (Rate Limit: 30k Token/min)")
print(f"   ⏱️  Geschätzte Gesamtdauer: ~{len(AGENTEN) * PAUSE_ZWISCHEN_AGENTEN // 60 + 1} Minuten\n")

for i, agent in enumerate(AGENTEN):
    print(f"{agent['emoji']} Agent: {agent['name']}...")

    response = api_aufruf_mit_retry(
        system_prompt=agent["aufgabe"],
        user_content=f"Analysiere diese Spezifikation (2 Dokumente):\n\n{spec_text}"
    )

    ergebnis = response.content[0].text
    ergebnisse.append({
        "agent": agent["name"],
        "emoji": agent["emoji"],
        "text": ergebnis,
        "input_token": response.usage.input_tokens,
        "output_token": response.usage.output_tokens,
    })

    kosten_input = response.usage.input_tokens * 3 / 1_000_000
    kosten_output = response.usage.output_tokens * 15 / 1_000_000
    print(f"   ✓ {response.usage.input_tokens:,} Input / {response.usage.output_tokens:,} Output Token | ${kosten_input + kosten_output:.4f}")

    # Pause zwischen Agenten – verhindert Rate Limit
    if i < len(AGENTEN) - 1:
        print(f"   💤 Warte {PAUSE_ZWISCHEN_AGENTEN}s vor nächstem Agenten...", end="", flush=True)
        time.sleep(PAUSE_ZWISCHEN_AGENTEN)
        print(" weiter.")

# --- Bericht schreiben ---
print(f"\n📝 Schreibe Bericht: {output_datei}")

total_input = sum(e["input_token"] for e in ergebnisse)
total_output = sum(e["output_token"] for e in ergebnisse)
total_kosten = (total_input * 3 + total_output * 15) / 1_000_000

with open(output_datei, "w", encoding="utf-8") as f:
    f.write(f"# Spezifikationsanalyse\n\n")
    f.write(f"**Dokumente:** {', '.join(PDF_DATEIEN)}\n")
    f.write(f"**Datum:** {datetime.now().strftime('%d.%m.%Y %H:%M')}\n")
    f.write(f"**Modell:** {MODELL}\n")
    f.write(f"**Gesamtkosten:** ${total_kosten:.4f} USD\n")
    f.write(f"**Token gesamt:** {total_input:,} Input / {total_output:,} Output\n\n")
    f.write("---\n\n")

    for e in ergebnisse:
        f.write(f"## {e['emoji']} {e['agent']}\n\n")
        f.write(e["text"])
        f.write("\n\n---\n\n")

print(f"\n✅ Fertig! Gesamtkosten: ${total_kosten:.4f} USD")
print(f"📄 Ergebnis: {output_datei}")