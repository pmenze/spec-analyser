import pymupdf4llm

for datei in ["gemF_DiPag_V1.1.1.pdf", "gemSpec_DiPag_FD_V1.1.1.pdf"]:
    text = pymupdf4llm.to_markdown(datei)
    print(f"{datei}: {len(text)} Zeichen, ca. {len(text)//4} Token")
    print(f"Vorschau: {text[:200]}\n")