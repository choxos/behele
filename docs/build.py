"""Copy the rules and fonts beside the offline demo."""
import json
import shutil
from pathlib import Path

DOCS = Path(__file__).resolve().parent
ROOT = DOCS.parent
FAMILIES = {"ckb": "Sorani", "kmr": "Kurmanji"}


def main():
    bundles = {}
    fonts = []
    for lang, family in FAMILIES.items():
        rules = json.loads((ROOT / "rules" / f"{lang}.json").read_text(encoding="utf-8"))
        payload = json.dumps(rules, ensure_ascii=False, separators=(",", ":"))
        files = [ROOT / "fonts" / f"Behele{family}{notes}-Regular.woff2" for notes in ("", "Notes")]
        sizes = [file.stat().st_size for file in files]
        bundles[lang] = (
            "globalThis.BeheleRules ??= Object.create(null);\n"
            f"globalThis.BeheleRules.{lang} = {payload};\n"
            "globalThis.BeheleSizes ??= Object.create(null);\n"
            f"globalThis.BeheleSizes.{lang} = {sizes};\n"
        )
        fonts.extend(files)
    for lang, bundle in bundles.items():
        (DOCS / f"rules-{lang}.js").write_text(bundle, encoding="utf-8")
    for font in fonts:
        shutil.copyfile(font, DOCS / font.name)
    shutil.copyfile(ROOT / "examples/fix.js", DOCS / "fix.js")


if __name__ == "__main__":
    main()
