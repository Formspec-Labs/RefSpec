"""Print where the newest laws went in the U.S. Code, from the House's classification table.

usage: python3 -I placements.py tbl119pl_2nd.html.xz > placements.tsv

The House adds a law to this table first and to Table III later. "What" keeps its word for what the law did there:
nothing for a change, "nt" for a note, "new" for a new section, "repealed" or "omitted" for text the law removed.
"""

import html
import lzma
import re
import sys

with lzma.open(sys.argv[1], "rt", encoding="utf8") as file:
    text = html.unescape(re.sub(r"<[^>]+>", "", file.read()))
start = text.index("-------------      -----------")
print("law", "act_section", "title", "section", "what", "page", sep="\t")
rows = 0
for line in text[start:].splitlines()[1:]:
    # Fixed columns: title, section, description, law, section of the law, page.
    found = re.match(r"(\d+)(A?) +(\S+(?: to \S+)?) +(.*?) *\b(119-\d+)\b(.*?)(\S*)$", line.rstrip())
    if not found:
        if re.search(r"119-\d", line):
            raise SystemExit(f"not read: {line!r}")
        continue
    title, appendix, section, what, law, act, page = found.groups()
    rows += 1
    print(law, act.strip(), title + (" App." if appendix else ""), section, what.strip(), page, sep="\t")
print(rows, "places", file=sys.stderr)
