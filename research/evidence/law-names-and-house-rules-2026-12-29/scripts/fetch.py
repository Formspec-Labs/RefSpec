"""Fetch what two texts of the explorer rest on: the laws that U.S. Code sections belong to, and the rules in the house.

usage: python3 fetch.py [xml_uscAll@119-102.zip]    (writes next to this folder; downloads the zip if it is not given)

credits.tsv.xz: for each section of the Code, the first law in its source credit, in the House's words. That is the law
the section is part of: "June 30, 1948, ch. 758, title I, § 101, as added Pub. L. 92-500, ...". What follows the first
semicolon only amended it, so it is left out.
rules.json.xz: the text of the CFR part that each object in the house shows first, a paragraph a line.
"""

import contextlib
import gzip
import hashlib
import html
import json
import lzma
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

OUT = Path(__file__).resolve().parents[1]
CODE = "https://uscode.house.gov/download/releasepoints/us/pl/119/102/xml_uscAll@119-102.zip"
CODE_SHA256 = "55c8d19543c4a972a33e33532b592ac3984c83fdcb04de9f5a64ef1f8483d300"
RULES_DATE = "2026-12-21"
RULES = "7-1212 7-1214 7-1215 16-23 16-1250 16-1500 16-1507 16-1512 16-1513 16-1630 16-1700 16-1750 21-118 21-135 21-740 21-1030 24-5 24-960 40-745 47-79"
START = re.compile(r'<section [^>]*?identifier="/us/usc/t(\d+)/s([^"/]+)"')
CREDIT = re.compile(r"<sourceCredit[^>]*>(.*?)</sourceCredit>", re.S)


def flat(markup):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", markup)).split())


def get(url):
    """eCFR answers 406 unless the request allows compression, and 429 when asked too fast."""
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "gzip"})
    for wait in (10, 30, 60, 120, None):
        try:
            with urllib.request.urlopen(request, timeout=600) as response:
                body = response.read()
                return gzip.decompress(body) if response.headers.get("Content-Encoding") == "gzip" else body
        except urllib.error.HTTPError as error:
            if wait is None or error.code not in (429, 500, 502, 503, 504):
                raise
            time.sleep(wait)


def credits(path):
    yield "title", "section", "first"
    with zipfile.ZipFile(path) as files:
        for name in sorted(files.namelist()):
            if not re.search(r"usc\d+\.xml$", name):
                continue
            text = files.read(name).decode()
            starts = list(START.finditer(text))
            for one, after in zip(starts, [*starts[1:], None]):
                credit = CREDIT.search(text, one.end(), after.start() if after else len(text))
                if credit:
                    first = flat(credit[1]).replace("\u2013", "-").removeprefix("(").partition("; ")[0]
                    for section in one[2].split(" ")[0].replace("\u2013", "-").split("..."):
                        yield one[1], section, first


def main():
    with (
        contextlib.nullcontext(Path(sys.argv[1]))
        if len(sys.argv) > 1
        else tempfile.TemporaryDirectory()
    ) as chosen:
        if len(sys.argv) > 1:
            path = chosen
        else:
            path = Path(chosen) / "usc.zip"
            path.write_bytes(get(CODE))
        if hashlib.sha256(path.read_bytes()).hexdigest() != CODE_SHA256:
            raise SystemExit("the U.S. Code zip is not the pinned one")
        rows = list(credits(path))
    (OUT / "credits.tsv.xz").write_bytes(lzma.compress("".join("\t".join(r) + "\n" for r in rows).encode(), preset=9))
    print(len(rows) - 1, "sections with a source credit")
    rules = {}
    for key in RULES.split():
        title, part = key.split("-")
        xml = get(f"https://www.ecfr.gov/api/versioner/v1/full/{RULES_DATE}/title-{title}.xml?part={part}").decode()
        rules[key] = [line for line in map(flat, re.split(r"</(?:P|HEAD|FP|TD|TH|AUTH|SOURCE)>", xml)) if line]
        print(key, len(rules[key]), "lines", rules[key][0][:80])
    (OUT / "rules.json.xz").write_bytes(lzma.compress(json.dumps({"date": RULES_DATE, "parts": rules}, ensure_ascii=False).encode(), preset=9))


if __name__ == "__main__":
    main()
