"""
Spezifikationsanalyse mit KI-Agenten
=====================================
Quellen:
  1. spezifikation_teil1.pdf  – deine Spezifikation Teil 1
  2. spezifikation_teil2.pdf  – deine Spezifikation Teil 2
  3. FHIR Package              – automatisch von packages.simplifier.net geladen
  4. FHIR Guide (narrativ)     – Schlüsselseiten des Implementierungsleitfadens

Voraussetzungen:
  pip install anthropic pymupdf4llm python-dotenv requests beautifulsoup4
  .env-Datei mit ANTHROPIC_API_KEY=sk-ant-...
"""

import anthropic
import pymupdf4llm
import requests
import tarfile
import io
import json
import os
import glob
import time
from datetime import datetime
from dotenv import load_dotenv

# ─────────────────────────────────────────────
# KONFIGURATION – hier anpassen
# ─────────────────────────────────────────────

PDF_DATEIEN = [
    "gemF_DiPag_V1.1.1.pdf",   # ← Dateiname anpassen
    "gemSpec_DiPag_FD_V1.1.1.pdf",   # ← Dateiname anpassen
]

FHIR_PACKAGE_URL = "https://packages.simplifier.net/de.gematik.dipag/1.0.6"
FHIR_PACKAGE_CACHE = "fhir_package_konvertiert.txt"   # wird beim ersten Lauf erstellt

FHIR_GUIDE_CACHE = "fhir_guide_narrativ.txt"          # wird beim ersten Lauf erstellt
FHIR_GUIDE_SEITEN = [
    "https://simplifier.net/guide/digitalepatientenrechnung-implementierungsleitfaden/Startseite?version=1.0.6",
    "https://simplifier.net/guide/digitalepatientenrechnung-implementierungsleitfaden/Startseite/Über-diese-Spezifikation/Zweckbestimmung?version=1.0.6",
    "https://simplifier.net/guide/digitalepatientenrechnung-implementierungsleitfaden/Startseite/Über-diese-Spezifikation/Use-Cases?version=1.0.6",
    "https://simplifier.net/guide/digitalepatientenrechnung-implementierungsleitfaden/Startseite/Über-diese-Spezifikation/Akteure-und-Interaktionen?version=1.0.6",
    "https://simplifier.net/guide/digitalepatientenrechnung-implementierungsleitfaden/Startseite/Über-diese-Spezifikation/Begriffsdefinitionen?version=1.0.6",
    "https://simplifier.net/guide/digitalepatientenrechnung-implementierungsleitfaden/Startseite/Szenarien/RE-PS-als-Akteur?version=1.0.6",
    "https://simplifier.net/guide/digitalepatientenrechnung-implementierungsleitfaden/Startseite/Szenarien/DiPag-FdV-als-Akteur?version=1.0.6",
    "https://simplifier.net/guide/digitalepatientenrechnung-implementierungsleitfaden/Startseite/Szenarien/ITSys-KTR-als-Akteur?version=1.0.6",
    "https://simplifier.net/guide/digitalepatientenrechnung-implementierungsleitfaden/Startseite/Artefakte-Inhalte?version=1.0.6",
    "https://simplifier.net/guide/digitalepatientenrechnung-implementierungsleitfaden/Startseite/Artefakte-Metadaten?version=1.0.6",
]

MODELL = "claude-sonnet-4-6"
MAX_OUTPUT_TOKEN = 4000
PAUSE_ZWISCHEN_AGENTEN = 90   # Sekunden; erhöht wegen mehr Input-Token

# ─────────────────────────────────────────────
# HILFSFUNKTIONEN
# ─────────────────────────────────────────────

def fhir_json_zu_text(pfad):
    """Extrahiert die wesentlichen Informationen aus einer FHIR JSON-Ressource."""
    with open(pfad, encoding="utf-8") as f:
        res = json.load(f)

    rt    = res.get("resourceType", "?")
    name  = res.get("name") or res.get("id", "?")
    url   = res.get("url", "")
    desc  = (res.get("description") or "").strip()[:300]
    purpose = (res.get("purpose") or "").strip()[:200]

    lines = [f"### {rt}: {name}"]
    if url:
        lines.append(f"Canonical: {url}")
    if desc:
        lines.append(f"Beschreibung: {desc}")
    if purpose:
        lines.append(f"Zweck: {purpose}")

    # StructureDefinition: Must-Support + Error-Constraints
    if rt == "StructureDefinition":
        base    = res.get("baseDefinition", "")
        kind    = res.get("kind", "")
        status  = res.get("status", "")
        lines.append(f"Basis: {base} | Kind: {kind} | Status: {status}")

        diff = res.get("differential", {}).get("element", [])
        snap = res.get("snapshot",     {}).get("element", [])
        elemente = snap if snap else diff

        ms = [e["path"] for e in elemente if e.get("mustSupport") and "path" in e]
        if ms:
            lines.append(f"Must-Support ({len(ms)}): {', '.join(ms)}")

        constraints = []
        for e in elemente:
            for c in e.get("constraint", []):
                if c.get("severity") == "error":
                    constraints.append(f"  {e.get('path','?')}: {c.get('human','')}")
        if constraints:
            lines.append("Fehler-Constraints:")
            lines.extend(constraints[:20])

        # Kardinalitätsänderungen
        kard = []
        for e in diff:
            p = e.get("path", "")
            mn = e.get("min")
            mx = e.get("max")
            if mn is not None or mx is not None:
                kard.append(f"  {p}: {mn}..{mx}")
        if kard:
            lines.append("Kardinalitäten (Diff):")
            lines.extend(kard[:30])

    # ValueSet: alle Codes
    if rt == "ValueSet":
        for inc in res.get("compose", {}).get("include", []):
            sys = inc.get("system", "")
            codes = [f"{c.get('code','')}: {c.get('display','')}"
                     for c in inc.get("concept", [])]
            if codes:
                lines.append(f"Codes ({sys}): {' | '.join(codes)}")

    # CodeSystem
    if rt == "CodeSystem":
        concepts = res.get("concept", [])
        codes = [f"{c.get('code','')}: {c.get('display','')}" for c in concepts[:30]]
        if codes:
            lines.append(f"Codes: {' | '.join(codes)}")

    # CapabilityStatement
    if rt == "CapabilityStatement":
        for rest in res.get("rest", []):
            for resource in rest.get("resource", []):
                rtype = resource.get("type", "")
                ops   = [i.get("code") for i in resource.get("interaction", [])]
                search = [s.get("name") for s in resource.get("searchParam", [])]
                lines.append(f"  Resource {rtype}: Operationen={ops} | Suche={search}")
            for op in rest.get("operation", []):
                lines.append(f"  Operation: {op.get('name')} → {op.get('definition','')}")

    # OperationDefinition
    if rt == "OperationDefinition":
        code   = res.get("code", "")
        system = res.get("system", False)
        inst   = res.get("instance", False)
        params = [f"{p.get('name')} ({p.get('use')}, {p.get('type','')})"
                  for p in res.get("parameter", [])]
        lines.append(f"Operation: ${code} | System={system} | Instance={inst}")
        if params:
            lines.append(f"Parameter: {', '.join(params[:15])}")

    # SearchParameter
    if rt == "SearchParameter":
        lines.append(f"Type: {res.get('type','')} | Expression: {res.get('expression','')}")

    return "\n".join(lines)


def lade_fhir_package(url, cache_pfad):
    """Lädt das FHIR-Package, konvertiert es zu Text, cached das Ergebnis."""
    if os.path.exists(cache_pfad):
        print(f"   ✓ Cache gefunden: {cache_pfad}")
        with open(cache_pfad, encoding="utf-8") as f:
            return f.read()

    print(f"   ⬇️  Lade FHIR-Package von {url} ...")
    r = requests.get(url, timeout=60)
    r.raise_for_status()

    texte = []
    with tarfile.open(fileobj=io.BytesIO(r.content), mode="r:gz") as tar:
        for member in tar.getmembers():
            if not member.name.endswith(".json"):
                continue
            if os.path.basename(member.name) in ("package.json", ".index.json"):
                continue
            try:
                f = tar.extractfile(member)
                if f is None:
                    continue
                res = json.load(f)
                # Nur relevante Ressourcentypen
                rt = res.get("resourceType", "")
                if rt not in ("StructureDefinition", "ValueSet", "CodeSystem",
                              "CapabilityStatement", "OperationDefinition",
                              "SearchParameter", "NamingSystem"):
                    continue
                # Temporär speichern zum Konvertieren
                tmp = f"/tmp/_fhir_{os.path.basename(member.name)}"
                with open(tmp, "w", encoding="utf-8") as out:
                    json.dump(res, out)
                texte.append(fhir_json_zu_text(tmp))
                os.remove(tmp)
            except Exception as e:
                print(f"   ⚠️  Übersprungen: {member.name} ({e})")

    ergebnis = "\n\n---\n\n".join(texte)
    with open(cache_pfad, "w", encoding="utf-8") as f:
        f.write(ergebnis)

    print(f"   ✓ {len(texte)} FHIR-Ressourcen konvertiert → {cache_pfad}")
    return ergebnis


def lade_guide_seiten(seiten, cache_pfad):
    """Scraped die Narrativ-Seiten des Implementation Guides, cached das Ergebnis."""
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        print("   ⚠️  beautifulsoup4 nicht installiert – Guide-Seiten werden übersprungen.")
        print("       Installieren mit: pip install beautifulsoup4")
        return ""

    if os.path.exists(cache_pfad):
        print(f"   ✓ Cache gefunden: {cache_pfad}")
        with open(cache_pfad, encoding="utf-8") as f:
            return f.read()

    print(f"   🌐 Scrape {len(seiten)} Guide-Seiten ...")
    texte = []
    headers = {"User-Agent": "Mozilla/5.0 (compatible; spec-analyzer/1.0)"}

    for url in seiten:
        try:
            r = requests.get(url, headers=headers, timeout=30)
            r.raise_for_status()
            soup = BeautifulSoup(r.text, "html.parser")

            # Navigation, Header, Footer entfernen
            for tag in soup.find_all(["nav", "header", "footer", "script", "style"]):
                tag.decompose()

            # Hauptinhalt extrahieren
            main = (soup.find("main") or
                    soup.find("article") or
                    soup.find("div", class_="content") or
                    soup.body)
            text = main.get_text(separator="\n", strip=True) if main else ""

            # Sehr lange Profilseiten kürzen (enthalten FHIR-Tabellen die wir schon haben)
            if len(text) > 8000:
                text = text[:8000] + "\n[... gekürzt ...]"

            texte.append(f"### Seite: {url}\n\n{text}")
            print(f"   ✓ {url[-60:]}: {len(text):,} Zeichen")
            time.sleep(1.5)   # höfliches Crawling

        except Exception as e:
            print(f"   ⚠️  Fehler bei {url}: {e}")

    ergebnis = "\n\n---\n\n".join(texte)
    with open(cache_pfad, "w", encoding="utf-8") as f:
        f.write(ergebnis)

    print(f"   ✓ Guide-Seiten gespeichert → {cache_pfad}")
    return ergebnis


def api_aufruf_mit_retry(client, system_prompt, user_content, modell, max_token, max_versuche=5):
    """API-Aufruf mit automatischem Retry bei Rate Limit."""
    for versuch in range(1, max_versuche + 1):
        try:
            return client.messages.create(
                model=modell,
                max_tokens=max_token,
                system=system_prompt,
                messages=[{"role": "user", "content": user_content}]
            )
        except anthropic.RateLimitError:
            if versuch == max_versuche:
                raise
            wartezeit = 60 * versuch
            print(f"   ⏳ Rate Limit – warte {wartezeit}s (Versuch {versuch}/{max_versuche})...")
            time.sleep(wartezeit)


# ─────────────────────────────────────────────
# AGENTEN-DEFINITIONEN
# ─────────────────────────────────────────────

KONTEXT_HINWEIS = """
Die Eingabe besteht aus MEHREREN DOKUMENTEN, getrennt durch ---DOKUMENTGRENZE---:
  1. Spezifikation Teil 1 (PDF)
  2. Spezifikation Teil 2 (PDF)
  3. FHIR Implementation Guide – Narrative (Use Cases, Szenarien, Begriffe)
  4. FHIR Package – Profile, Extensions, ValueSets, CapabilityStatements (technisch)

Kennzeichne jeden Befund mit dem Kürzel der Quelle:
  [SPEC1], [SPEC2], [FHIR-NAR], [FHIR-PKG], oder [SPEC↔FHIR] für Konflikte zwischen Spezifikation und FHIR.
"""

AGENTEN = [
    {
        "name": "Konsistenzprüfer",
        "emoji": "🔍",
        "aufgabe": f"""Du bist ein erfahrener Requirements Engineer und FHIR-Spezialist.
{KONTEXT_HINWEIS}

Analysiere alle Quellen auf WIDERSPRÜCHE und INKONSISTENZEN.
Achte besonders auf Konflikte zwischen der Spezifikation (SPEC) und den FHIR-Artefakten (FHIR),
z.B. Anforderungen in SPEC die im FHIR-Profil fehlen oder anders umgesetzt sind.

Erstelle eine Markdown-Tabelle:
| Nr | Quelle(n) | Fundstelle A | Fundstelle B | Widerspruch | Schweregrad |
|---|---|---|---|---|---|

Schweregrade: 🔴 hoch (blockiert Implementierung) | 🟡 mittel | 🟢 niedrig

Zitiere den Originaltext (max. 1 Satz je Fundstelle).
Sortiere nach Schweregrad absteigend."""
    },
    {
        "name": "Lückenfinder",
        "emoji": "❓",
        "aufgabe": f"""Du bist ein erfahrener Business Analyst und FHIR-Spezialist.
{KONTEXT_HINWEIS}

Analysiere alle Quellen auf LÜCKEN und OFFENE ENTSCHEIDUNGEN.
Achte besonders auf:
- Anforderungen in SPEC, für die kein FHIR-Mapping existiert
- FHIR-Profile mit Must-Support-Elementen, die in SPEC nicht erwähnt sind
- Fehlende Fehlerbehandlung in OperationDefinitions
- Offene Entscheidungen bzgl. Kardinalitäten oder Binding-Stärken

Erstelle eine Markdown-Tabelle:
| Nr | Quelle | Thema | Beschreibung der Lücke | Auswirkung | Empfohlene Klärung |
|---|---|---|---|---|---|"""
    },
    {
        "name": "FHIR-Implementierbarkeits-Analyst",
        "emoji": "⚙️",
        "aufgabe": f"""Du bist ein erfahrener FHIR-Architekt und Software-Architekt.
{KONTEXT_HINWEIS}

Analysiere alle Quellen auf IMPLEMENTIERBARKEITSRISIKEN, speziell:
- Technisch problematische FHIR-Profilkonstrukte (komplexe Slicing-Regeln, unklare Constraints)
- CapabilityStatement-Anforderungen die schwer umsetzbar sind
- Kardinalitäten im FHIR-Profil die mit der Spezifikation in Konflikt stehen
- OperationDefinitions mit unklaren oder fehlenden Parametern
- Abhängigkeiten auf externe Packages (de.basisprofil.r4, hl7.fhir.r4.core) die Einschränkungen erzeugen
- Nicht-funktionale Anforderungen (Performance, Sicherheit) aus SPEC die kein FHIR-Äquivalent haben

Erstelle eine Markdown-Tabelle:
| Nr | Quelle | Artefakt / Anforderung | Risiko | Begründung | Lösungsvorschlag |
|---|---|---|---|---|---|"""
    },
    {
        "name": "Testbarkeits-Reviewer",
        "emoji": "✅",
        "aufgabe": f"""Du bist ein erfahrener Testmanager und FHIR-Validator-Spezialist.
{KONTEXT_HINWEIS}

Analysiere alle Quellen auf NICHT-TESTBARE oder SCHWER VALIDIERBARE Anforderungen:
- Anforderungen in SPEC ohne messbare Akzeptanzkriterien
- FHIR-Constraints (Invarianten) die nicht maschinell prüfbar sind
- Must-Support-Elemente ohne klare Testszenarien
- Weichmacher in SPEC und FHIR-Beschreibungen
- Fehlende Beispielressourcen im Package für kritische Szenarien
- ValueSet-Bindings mit "preferred" oder "example" Stärke wo "required" nötig wäre

Erstelle eine Markdown-Tabelle:
| Nr | Quelle | Anforderung / Artefakt | Problem | Verbesserungsvorschlag |
|---|---|---|---|---|"""
    },
    {
        "name": "Interpretationsspielraum-Detektor",
        "emoji": "🎯",
        "aufgabe": f"""Du bist ein erfahrener Requirements Engineer und FHIR-Spezialist.
{KONTEXT_HINWEIS}

Analysiere alle Quellen auf MEHRDEUTIGKEITEN und INTERPRETATIONSSPIELRÄUME:
- Ambigue Formulierungen in SPEC mit mehreren Lesarten
- FHIR-Profile mit "open" Slicing wo Einschränkung sinnvoll wäre
- SOLL vs. MUSS Verwechslungen (RFC 2119: MUST/SHALL vs. SHOULD)
- Begriffe die in SPEC und FHIR-Guide unterschiedlich verwendet werden
- Extensions mit unklarem Verwendungszweck
- Kardinalitäten 0..* wo eine obere Schranke erwartet wird

Erstelle eine Markdown-Tabelle:
| Nr | Quelle | Originaltext / Artefakt | Interpretation A | Interpretation B | Empfehlung |
|---|---|---|---|---|---|"""
    },
    {
        "name": "SPEC-zu-FHIR-Mapping-Prüfer",
        "emoji": "🔗",
        "aufgabe": f"""Du bist ein erfahrener FHIR-Architekt.
{KONTEXT_HINWEIS}

Erstelle eine MAPPING-ANALYSE: Welche fachlichen Anforderungen der Spezifikation (SPEC1, SPEC2)
sind im FHIR Implementation Guide umgesetzt, und wo gibt es Lücken oder Abweichungen?

Erstelle zuerst eine Übersichtstabelle der wichtigsten fachlichen Anforderungsthemen:
| Nr | Fachliches Thema | In SPEC beschrieben | FHIR-Artefakt | Mapping vollständig? | Anmerkung |
|---|---|---|---|---|---|

Dann eine Liste der Top-10 kritischsten Mapping-Lücken mit Erklärung.

Zum Schluss: Gibt es FHIR-Artefakte im Package, für die keine fachliche Anforderung in SPEC erkennbar ist?"""
    },
]


# ─────────────────────────────────────────────
# HAUPTPROGRAMM
# ─────────────────────────────────────────────

def main():
    load_dotenv()
    client = anthropic.Anthropic()

    print("=" * 60)
    print("  Spezifikationsanalyse mit KI-Agenten")
    print("=" * 60)

    # ── 1. PDFs einlesen ──────────────────────────────────────
    print("\n📄 Schritt 1: PDFs einlesen")
    abschnitte = []
    for datei in PDF_DATEIEN:
        if not os.path.exists(datei):
            print(f"   ❌ Datei nicht gefunden: {datei}")
            print("      Bitte Dateinamen in der KONFIGURATION oben anpassen.")
            return
        text = pymupdf4llm.to_markdown(datei)
        abschnitte.append((f"Spezifikation: {datei}", text))
        print(f"   ✓ {datei}: {len(text):,} Zeichen, ~{len(text)//4:,} Token")

    # ── 2. FHIR Package laden ─────────────────────────────────
    print("\n📦 Schritt 2: FHIR Package laden")
    fhir_pkg_text = lade_fhir_package(FHIR_PACKAGE_URL, FHIR_PACKAGE_CACHE)
    print(f"   Größe: {len(fhir_pkg_text):,} Zeichen, ~{len(fhir_pkg_text)//4:,} Token")

    # ── 3. Guide-Seiten scrapen ───────────────────────────────
    print("\n🌐 Schritt 3: FHIR Guide-Seiten laden")
    fhir_guide_text = lade_guide_seiten(FHIR_GUIDE_SEITEN, FHIR_GUIDE_CACHE)
    if fhir_guide_text:
        print(f"   Größe: {len(fhir_guide_text):,} Zeichen, ~{len(fhir_guide_text)//4:,} Token")

    # ── 4. Alles zusammenführen ───────────────────────────────
    print("\n🔗 Schritt 4: Quellen zusammenführen")
    alle_quellen = []
    for titel, text in abschnitte:
        alle_quellen.append(f"# {titel}\n\n{text}")
    if fhir_guide_text:
        alle_quellen.append(f"# FHIR Implementation Guide – Narrative\n\n{fhir_guide_text}")
    alle_quellen.append(f"# FHIR Package – Profile, Extensions, ValueSets\n\n{fhir_pkg_text}")

    spec_text = "\n\n---DOKUMENTGRENZE---\n\n".join(alle_quellen)
    gesamt_token = len(spec_text) // 4
    print(f"   Gesamt: {len(spec_text):,} Zeichen, ~{gesamt_token:,} Token")

    if gesamt_token > 180_000:
        print("   ⚠️  Warnung: Sehr nahe am Kontextlimit (200k).")
        print("      Tipp: FHIR_GUIDE_SEITEN reduzieren oder Package-Filter einschränken.")
    elif gesamt_token > 150_000:
        print("   ℹ️  Hinweis: Viele Token – Analyse funktioniert, kostet etwas mehr.")
    else:
        print("   ✅ Token-Menge im grünen Bereich.")

    # ── 5. Analyse durchführen ───────────────────────────────
    print(f"\n🚀 Schritt 5: Analyse mit {len(AGENTEN)} Agenten")
    print(f"   Modell: {MODELL}")
    print(f"   Pause zwischen Agenten: {PAUSE_ZWISCHEN_AGENTEN}s")
    geschaetzte_min = (len(AGENTEN) * PAUSE_ZWISCHEN_AGENTEN) // 60 + 2
    print(f"   Geschätzte Gesamtdauer: ~{geschaetzte_min} Minuten\n")

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_datei = f"analyse_{timestamp}.md"
    ergebnisse = []

    for i, agent in enumerate(AGENTEN):
        print(f"{agent['emoji']} [{i+1}/{len(AGENTEN)}] {agent['name']}...")

        response = api_aufruf_mit_retry(
            client=client,
            system_prompt=agent["aufgabe"],
            user_content=f"Analysiere die folgende Spezifikation:\n\n{spec_text}",
            modell=MODELL,
            max_token=MAX_OUTPUT_TOKEN,
        )

        ergebnis = response.content[0].text
        ergebnisse.append({
            "agent":        agent["name"],
            "emoji":        agent["emoji"],
            "text":         ergebnis,
            "input_token":  response.usage.input_tokens,
            "output_token": response.usage.output_tokens,
        })

        ki  = response.usage.input_tokens  * 3  / 1_000_000
        ko  = response.usage.output_tokens * 15 / 1_000_000
        print(f"   ✓ {response.usage.input_tokens:,} In / {response.usage.output_tokens:,} Out Token | ${ki+ko:.4f}")

        if i < len(AGENTEN) - 1:
            print(f"   💤 Warte {PAUSE_ZWISCHEN_AGENTEN}s ...", end="", flush=True)
            time.sleep(PAUSE_ZWISCHEN_AGENTEN)
            print(" weiter.")

    # ── 6. Bericht schreiben ──────────────────────────────────
    print(f"\n📝 Schreibe Bericht: {output_datei}")

    total_in  = sum(e["input_token"]  for e in ergebnisse)
    total_out = sum(e["output_token"] for e in ergebnisse)
    total_cost = (total_in * 3 + total_out * 15) / 1_000_000

    with open(output_datei, "w", encoding="utf-8") as f:
        f.write("# Spezifikationsanalyse\n\n")
        f.write(f"**Dokumente:** {', '.join(PDF_DATEIEN)}\n")
        f.write(f"**FHIR Package:** {FHIR_PACKAGE_URL}\n")
        f.write(f"**Datum:** {datetime.now().strftime('%d.%m.%Y %H:%M')}\n")
        f.write(f"**Modell:** {MODELL}\n")
        f.write(f"**Gesamtkosten:** ${total_cost:.4f} USD\n")
        f.write(f"**Token gesamt:** {total_in:,} Input / {total_out:,} Output\n\n")
        f.write("## Quellen\n")
        f.write(f"- Spezifikation: {', '.join(PDF_DATEIEN)}\n")
        f.write(f"- FHIR Package: `{FHIR_PACKAGE_URL}`\n")
        f.write(f"- FHIR Guide: {len(FHIR_GUIDE_SEITEN)} Seiten gecrawlt\n\n")
        f.write("---\n\n")

        for e in ergebnisse:
            f.write(f"## {e['emoji']} {e['agent']}\n\n")
            f.write(e["text"])
            f.write("\n\n---\n\n")

    print(f"\n✅ Fertig!")
    print(f"   Kosten:  ${total_cost:.4f} USD")
    print(f"   Bericht: {output_datei}")
    print(f"\n   Tipp: In VS Code öffnen und Ctrl+Shift+V für Markdown-Vorschau drücken.")


if __name__ == "__main__":
    main()