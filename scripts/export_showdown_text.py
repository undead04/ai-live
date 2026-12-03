"""Export AbilitiesText and ItemsText from a local Pokémon Showdown build into data/showdown/*.json."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from typing import Any, Dict


def _default_showdown_dir() -> Path:
    return Path(__file__).resolve().parents[1].parent / "pokemon-showdown"


def _default_out_dir() -> Path:
    return Path(__file__).resolve().parents[1] / "data" / "showdown"


def export_showdown_text(showdown_dir: Path, out_dir: Path) -> Dict[str, int]:
    """Read compiled Showdown text modules via Node.js and write compact JSON files."""
    text_dir = showdown_dir / "dist" / "data" / "text"
    abilities_js = text_dir / "abilities.js"
    items_js = text_dir / "items.js"

    missing = [p for p in (abilities_js, items_js) if not p.is_file()]
    if missing:
        missing_str = ", ".join(str(p) for p in missing)
        raise FileNotFoundError(
            f"Missing compiled Showdown text files: {missing_str}. "
            f"Run `node build` inside {showdown_dir} first."
        )

    js_script = (
        "const ab = require(process.argv[1]).AbilitiesText;"
        "const it = require(process.argv[2]).ItemsText;"
        "const pick = (src) => {"
        "  const out = {};"
        "  for (const [k, v] of Object.entries(src || {})) {"
        "    if (!v || typeof v !== 'object') continue;"
        "    const desc = v.shortDesc || v.desc || '';"
        "    out[k] = { name: v.name || k, shortDesc: desc };"
        "  }"
        "  return out;"
        "};"
        "process.stdout.write(JSON.stringify({ abilities: pick(ab), items: pick(it) }));"
    )

    proc = subprocess.run(
        [
            "node",
            "-e",
            js_script,
            abilities_js.as_posix(),
            items_js.as_posix(),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    payload: Dict[str, Any] = json.loads(proc.stdout)

    out_dir.mkdir(parents=True, exist_ok=True)
    counts: Dict[str, int] = {}
    for key in ("abilities", "items"):
        data = payload.get(key) or {}
        target = out_dir / f"{key}.json"
        target.write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True, indent=1) + "\n",
            encoding="utf-8",
        )
        counts[key] = len(data)

    randbats_src = showdown_dir / "data" / "random-battles" / "gen9" / "sets.json"
    if randbats_src.is_file():
        sets_data = json.loads(randbats_src.read_text(encoding="utf-8"))
        (out_dir / "randbats_gen9_sets.json").write_text(
            json.dumps(sets_data, ensure_ascii=False, sort_keys=True, indent=1) + "\n",
            encoding="utf-8",
        )
        counts["randbats_gen9_sets"] = len(sets_data)
    else:
        print(f"[WARN] Random-battle sets file not found: {randbats_src}", file=sys.stderr)
        counts["randbats_gen9_sets"] = 0

    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description="Export Showdown abilities & items text JSON.")
    parser.add_argument(
        "--showdown-dir",
        type=Path,
        default=_default_showdown_dir(),
        help="Path to local pokemon-showdown clone (default: ../pokemon-showdown)",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=_default_out_dir(),
        help="Output directory for JSON files (default: data/showdown)",
    )
    args = parser.parse_args()

    try:
        counts = export_showdown_text(args.showdown_dir, args.out_dir)
    except FileNotFoundError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        print(f"[ERROR] Node failed: {exc.stderr}", file=sys.stderr)
        return exc.returncode or 1

    print(
        f"Exported {counts['abilities']} abilities, {counts['items']} items, "
        f"and {counts['randbats_gen9_sets']} randbats species to {args.out_dir}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
