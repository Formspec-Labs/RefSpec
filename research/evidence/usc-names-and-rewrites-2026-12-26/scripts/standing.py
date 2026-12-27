"""Print which law first wrote each section of the titles that Congress enacted as law, and its number then.

usage: python3 -I standing.py xml_uscAll_119-102.zip > standing.tsv

The Code prints this as the section's source credit: "(June 25, 1948, ch. 645, 62 Stat. 694, § 210, formerly § 214;
renumbered § 210, Pub. L. 87-849, ...)". Laws from 1957 on go by their number, older ones by their year.
"""

import html
import re
import sys
import zipfile

TITLES = {1, 3, 4, 5, 9, 10, 11, 13, 14, 17, 18, 23, 26, 28, 31, 32, 35, 36, 37, 38, 39, 40, 41, 44, 46, 49, 51, 54}
START = re.compile(r'<section [^>]*?identifier="/us/usc/t(\d+)/s([^"/]+)"')
CREDIT = re.compile(r"<sourceCredit[^>]*>(.*?)</sourceCredit>", re.S)
unread = []

print("title", "section", "first_law", "first_number", "renumbered_by", sep="\t")
with zipfile.ZipFile(sys.argv[1]) as files:
    for name in sorted(files.namelist()):
        found = re.search(r"usc(\d+)\.xml$", name)
        if not found or int(found[1]) not in TITLES:
            continue
        text = files.read(name).decode()
        starts = list(START.finditer(text))
        for one, after in zip(starts, [*starts[1:], None]):
            credit = CREDIT.search(text, one.end(), after.start() if after else len(text))
            if not credit:
                continue
            words = " ".join(html.unescape(re.sub(r"<[^>]+>", "", credit[1])).split()).replace("\u2013", "-")
            first, *rest = words.strip("()").split("; ")
            section = one[2].replace("\u2013", "-")
            law = re.match(r"(?:Added )?(?:Pub\. L\. (\d+-\d+)|\w+\.? \d+, (\d{4}), ch\.)", first)
            if not law:
                unread.append((one[1], section, first[:90]))
                continue
            # "62 Stat. 694, § 210, formerly § 214": the act wrote it as section 214.
            _, _, after_pages = first.rpartition(" Stat. ")
            number = re.search(r"formerly § ?([\w-]+)", after_pages) or re.search(r"§ ?([\w-]+)", after_pages)
            later = [
                by[2]
                for part in rest
                for by in re.finditer(r"\brenumbered (?:and amended )?§ ?([\w-]+)[^;]*?Pub\. L\. ([\d-]+)", part)
                if by[1] == section
            ]
            print(one[1], section, law[1] or law[2], number[1] if number else section, " ".join(later), sep="\t")
print(len(unread), "source credits not read", *unread[:40], sep="\n", file=sys.stderr)
