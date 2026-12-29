"""Fetch every sentence of the U.S. Code that says what an act may be cited as.

usage: python3 short_titles.py [xml_uscAll@119-102.zip]    (writes next to this folder; downloads the zip if it is not given)

short-titles.tsv.xz has one row for each place, in the House's words:

title, section  the Code section that the words stand in or under
place           "text" for the section itself, or the heading of the note, as in "Short Title of 1998 Amendment"
words           the paragraph, cut to 1,500 characters
"""

import hashlib
import lzma
import re
import sys
import tempfile
import zipfile
from pathlib import Path

from fetch import CODE, CODE_SHA256, OUT, START, flat, get

NOTE = re.compile(r"<note\b[^>]*>(.*?)</note>", re.S)
HEADING = re.compile(r"<heading\b[^>]*>(.*?)</heading>", re.S)
PARAGRAPH = re.compile(r"</(?:p|content|chapeau|subsection)>")
CITED = re.compile(r"\b(?:cited as|(?:be|is) known as|(?:is|be) designated)\b", re.I)


def places(text):
    """(title, section, place, words) for each note or section with such a sentence."""
    starts = list(START.finditer(text))
    for one, after in zip(starts, [*starts[1:], None]):
        body = text[one.start() : after.start() if after else len(text)]
        section = one[2].split(" ")[0].replace("\u2013", "-")
        for note in NOTE.finditer(body):
            heading = HEADING.search(note[1])
            named = flat(heading[1]) if heading else ""
            for part in PARAGRAPH.split(note[1][heading.end() if heading else 0 :]):
                if CITED.search(words := flat(part)):
                    yield one[1], section, named or "note", words[:1500]
        for part in PARAGRAPH.split(NOTE.sub(" ", body).partition("<sourceCredit")[0]):
            if CITED.search(words := flat(part)):
                yield one[1], section, "text", words[:1500]


def main():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(folder) / "usc.zip"
        if len(sys.argv) == 1:
            path.write_bytes(get(CODE))
        if hashlib.sha256(path.read_bytes()).hexdigest() != CODE_SHA256:
            raise SystemExit("the U.S. Code zip is not the pinned one")
        rows = [("title", "section", "place", "words")]
        with zipfile.ZipFile(path) as files:
            for name in sorted(files.namelist()):
                if re.search(r"usc\d+\.xml$", name):
                    rows += places(files.read(name).decode())
    (OUT / "short-titles.tsv.xz").write_bytes(lzma.compress("".join("\t".join(row) + "\n" for row in rows).encode(), preset=9))
    print(len(rows) - 1, "places,", len({row[:2] for row in rows[1:]}), "sections")


if __name__ == "__main__":
    main()
