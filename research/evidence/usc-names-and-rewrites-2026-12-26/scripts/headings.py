"""Stream every USLM title in the annual zip into headings.tsv and toc.tsv.
usage: python3 -I extract.py ZIP OUTDIR"""
import collections, json, multiprocessing as mp, re, sys, zipfile
from xml.parsers import expat

ONE = r"/us/usc/t\d+[a-z]?/s[^/\s]+"
SECTION = re.compile(ONE + r"(?: " + ONE + ")*", re.I)   # "§§ 3, 4." carries two identifiers
SKIP = {"note", "notes", "quotedContent"}
LEVELS = {"title", "chapter", "subchapter"}

def parse(job):
    path, name = job
    stack, rows, toc = [], [], []       # stack: [tag, record or None]
    stats = collections.Counter()
    skip = foot = 0                     # depth inside notes/quotes; inside footnotes
    capture = None                      # (record, field, depth) while in a num/heading
    def start(tag, a):
        nonlocal skip, foot, capture
        rec = None
        if tag in SKIP: skip += 1
        if tag == "note" or (tag == "ref" and "footnoteRef" in a.get("class", "")): foot += 1
        ident = a.get("identifier", "")
        if tag == "section":
            if skip: stats["section_skipped_in_note_or_quote" + ("_with_usc_id" if SECTION.fullmatch(ident) else "")] += 1
            elif any(t == "section" for t, *_ in stack): stats["section_nested_in_section:" + ident] += 1   # quoted text not marked as such
            elif SECTION.fullmatch(ident): rec = {"id": ident, "status": a.get("status", ""), "num": [], "heading": []}; rows.append(rec); stats["two"] += " " in ident
            else: stats["section_other_id:" + (re.sub(r"\d+", "N", ident) or "(none)")] += 1
        elif tag in LEVELS:
            if skip: stats[tag + "_skipped"] += 1
            else: rec = {"id": ident, "num": [], "heading": []}; toc.append(rec); stats["toc_" + tag] += 1
        elif tag in ("num", "heading") and capture is None and not skip and stack and stack[-1][1]:
            capture = (stack[-1][1], tag, len(stack))
        stack.append((tag, rec, a.get("class", "")))
    def end(_):
        nonlocal skip, foot, capture
        tag, _r, cls = stack.pop()
        if tag in SKIP: skip -= 1
        if tag == "note" or (tag == "ref" and "footnoteRef" in cls): foot -= 1
        if capture and capture[2] == len(stack): capture = None
    def text(s):
        if capture and not foot: capture[0][capture[1]].append(s)
    p = expat.ParserCreate()
    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, end, text
    with zipfile.ZipFile(path) as z, z.open(name) as f: p.ParseFile(f)
    flat = lambda parts: " ".join("".join(parts).split())
    return (name, [(i, r["status"], flat(r["num"]), flat(r["heading"])) for r in rows for i in r["id"].split()],
            [(r["id"], flat(r["num"]), flat(r["heading"])) for r in toc], stats)

def write(path, header, rows):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for r in [header] + sorted(rows): f.write("\t".join(r) + "\n")

if __name__ == "__main__":
    src, out = sys.argv[1:]
    with zipfile.ZipFile(src) as z:
        names = [i.filename for i in sorted(z.infolist(), key=lambda i: -i.file_size) if i.filename.endswith(".xml")]
    with mp.Pool(6) as pool: res = list(pool.imap_unordered(parse, [(src, n) for n in names]))
    rows = [r for x in res for r in x[1]]; toc = [r for x in res for r in x[2]]
    write(out + "/headings.tsv", ("identifier", "status", "num", "heading"), rows)
    write(out + "/toc.tsv", ("identifier", "num", "heading"), toc)
    total = sum((x[3] for x in res), collections.Counter())
    dup = lambda rs: {k: v for k, v in collections.Counter(r[0] for r in rs).items() if v > 1}
    print(json.dumps({"files": len(res), "headings": len(rows), "toc": len(toc),
        "empty_heading": sum(not r[3] for r in rows), "empty_heading_by_status": collections.Counter(r[1] for r in rows if not r[3]),
        "empty_num": sum(not r[2] for r in rows), "toc_empty_heading": sum(not r[2] for r in toc), "toc_empty_id": sum(not r[0] for r in toc),
        "status": collections.Counter(r[1] for r in rows), "dup_ids": len(dup(rows)), "dup_sample": list(dup(rows).items())[:8],
        "toc_dup": list(dup(toc).items())[:8], "no_section_files": sorted(x[0] for x in res if not x[1]),
        "stats": total.most_common(40), "sections_with_two_ids": total["two"], "range_ids": sum("..." in r[0] for r in rows), "ids_with_space": sum(" " in r[0] for r in rows)}, indent=1, ensure_ascii=False))
