#!/usr/bin/env python3
"""Rebuild output/notes_template.md from existing metadata.json files.

Useful when the pipeline has already run and you just want to regenerate the
notes template — nothing is re-downloaded, re-transcribed, or re-screenshotted.

Run:  python regenerate_notes.py
"""

from pipeline import generate_notes_template


def main() -> int:
    generate_notes_template()
    print("Notes template saved to output/notes_template.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
