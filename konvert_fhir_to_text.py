import json, os, glob

def fhir_json_zu_text(pfad):
    """Extrahiert die wichtigsten Infos aus einer FHIR-Ressource."""
    with open(pfad, encoding="utf-8") as f:
        res = json.load(f)
    
    rt = res.get("resourceType", "?")
    name = res.get("name") or res.get("id", "?")
    url = res.get("url", "")
    desc = res.get("description", "")
    purpose = res.get("purpose", "")
    
    lines = [f"## {rt}: {name}", f"URL: {url}", f"Beschreibung: {desc}"]
    
    if purpose:
        lines.append(f"Zweck: {purpose}")
    
    # Für StructureDefinitions: Must-Support-Elemente extrahieren
    if rt == "StructureDefinition":
        snap = res.get("snapshot", {}).get("element", [])
        diff = res.get("differential", {}).get("element", [])
        ms_elemente = [
            e["path"] for e in (snap or diff)
            if e.get("mustSupport") and "path" in e
        ]
        constraints = [
            f"  - {e['path']}: {c.get('human','')}"
            for e in (snap or diff)
            for c in e.get("constraint", [])
            if c.get("severity") == "error"
        ]
        if ms_elemente:
            lines.append(f"Must-Support ({len(ms_elemente)}): {', '.join(ms_elemente[:20])}")
        if constraints:
            lines.append("Constraints (error):")
            lines.extend(constraints[:10])
    
    # Für ValueSets: Codes auflisten
    if rt == "ValueSet":
        includes = res.get("compose", {}).get("include", [])
        for inc in includes:
            system = inc.get("system", "")
            codes = [f"{c.get('code')}: {c.get('display','')}" for c in inc.get("concept", [])]
            if codes:
                lines.append(f"Codes ({system}): {'; '.join(codes[:15])}")
    
    # Für CapabilityStatements: Operationen
    if rt == "CapabilityStatement":
        for rest in res.get("rest", []):
            for resource in rest.get("resource", []):
                rtype = resource.get("type", "")
                ops = [i.get("code") for i in resource.get("interaction", [])]
                search = [s.get("name") for s in resource.get("searchParam", [])]
                lines.append(f"Resource {rtype}: {ops} | Suche: {search}")
    
    return "\n".join(lines)

# Alle Dateien konvertieren
package_dir = "fhir-package/package"
texte = []

for json_datei in sorted(glob.glob(f"{package_dir}/*.json")):
    dateiname = os.path.basename(json_datei)
    if dateiname.startswith(".") or dateiname == "package.json":
        continue
    try:
        texte.append(fhir_json_zu_text(json_datei))
    except Exception as e:
        print(f"Übersprungen: {dateiname} ({e})")

fhir_text = "\n\n---\n\n".join(texte)

with open("fhir_package_konvertiert.txt", "w", encoding="utf-8") as f:
    f.write(fhir_text)

print(f"Konvertiert: {len(texte)} Ressourcen")
print(f"Zeichen: {len(fhir_text):,}, ca. {len(fhir_text)//4:,} Token")