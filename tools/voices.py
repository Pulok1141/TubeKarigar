"""Refresh tubekarigar/voices.json from the voice service's own list. Run it when voices come or go:
.venv/Scripts/python.exe tools/voices.py"""
import asyncio
import json
import re
from pathlib import Path

import edge_tts

rows = []
for v in asyncio.run(edge_tts.list_voices()):
    place = re.search(r"\((.+)\)$", v["LocaleName"])
    name = v["ShortName"].split("-")[-1].removesuffix("Neural").removesuffix("Multilingual")
    rows.append({"id": v["ShortName"], "name": name, "gender": v["Gender"].lower(), "place": place[1] if place else v["LocaleName"]})
rows.sort(key=lambda r: r["id"])
out = Path(__file__).resolve().parent.parent / "tubekarigar" / "voices.json"
out.write_text("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]\n", "utf-8")
print(len(rows), "voices in", len({r["id"].split("-")[0] for r in rows}), "languages")
