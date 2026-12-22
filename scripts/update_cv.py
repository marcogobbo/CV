#!/usr/bin/env python3
"""Refresh the generated blocks of cv.tex from Scopus and the files in data/.

Only the text between "% BEGIN AUTO: name" and "% END AUTO: name" is rewritten.

  python3 scripts/update_cv.py             fetch Scopus, then rewrite cv.tex
  python3 scripts/update_cv.py --offline   rewrite cv.tex from the saved data only

Needs SCOPUS_API_KEY to fetch (and SCOPUS_INSTTOKEN if Elsevier gave you one).
Without a key, or if Scopus fails, the last saved result is used.
"""
import datetime as dt
import difflib
import json
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

AUTHOR_ID = "58739291800"
ME = "Gobbo M."
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CV = ROOT / "cv.tex"
MONTHS = ("January February March April May June July August September "
          "October November December").split()


def warn(message):
    prefix = "::warning::" if os.environ.get("GITHUB_ACTIONS") else "warning: "
    print(prefix + message, file=sys.stderr)


def load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def save(name, value):
    text = json.dumps(value, indent=2, ensure_ascii=False) + "\n"
    (DATA / name).write_text(text, encoding="utf-8")


def http_get(url, headers=None):
    request = urllib.request.Request(
        url, headers={"User-Agent": "cv-updater/1.0", **(headers or {})})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


# ---------------------------------------------------------------- LaTeX text

SPECIAL = {
    "\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "$": r"\$", "&": r"\&",
    "#": r"\#", "%": r"\%", "_": r"\_", "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}", "€": r"\texteuro{}", "\u00a0": "~",
    "\u2010": "-", "\u2011": "-", "\u2212": "$-$", "μ": r"$\mu$", "µ": r"$\mu$",
}
GREEK = {unicodedata.lookup(f"GREEK SMALL LETTER {n.upper()}"): rf"$\{n}$" for n in
         "alpha beta gamma delta epsilon zeta eta theta iota kappa nu xi pi rho "
         "sigma tau phi chi psi omega".split()}


def escape(text):
    """Turn plain text into LaTeX, including Greek and super/subscript digits."""
    out = []
    for char in text:
        kind = unicodedata.decomposition(char)
        if char in SPECIAL:
            out.append(SPECIAL[char])
        elif char in GREEK:
            out.append(GREEK[char])
        elif kind.startswith("<super>"):
            out.append(f"$^{{{unicodedata.normalize('NFKC', char)}}}$")
        elif kind.startswith("<sub>"):
            out.append(f"$_{{{unicodedata.normalize('NFKC', char)}}}$")
        else:
            out.append(char)
    return "".join(out).replace("}$$^{", "").replace("}$$_{", "")


def plain(text):
    """Remove markup such as <sup> that publishers leave in titles."""
    return " ".join(re.sub(r"<[^>]+>", "", text).split())


def key(title):
    """Title reduced to letters and digits, for comparing two sources."""
    title = re.sub(r"\\[a-zA-Z]+", "", plain(title))
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", title).lower())


# ------------------------------------------------------------------- Sources

def fetch_scopus(api_key):
    headers = {"X-ELS-APIKey": api_key, "Accept": "application/json"}
    if os.environ.get("SCOPUS_INSTTOKEN"):
        headers["X-ELS-Insttoken"] = os.environ["SCOPUS_INSTTOKEN"]
    entries, total = [], 1
    while len(entries) < total:
        query = urllib.parse.urlencode({
            "query": f"AU-ID({AUTHOR_ID})", "count": 25, "start": len(entries)})
        page = json.loads(http_get(
            f"https://api.elsevier.com/content/search/scopus?{query}", headers))
        results = page["search-results"]
        total = int(results["opensearch:totalResults"])
        batch = [e for e in results.get("entry", []) if "error" not in e]
        if not batch:
            break
        entries += batch
    if not entries or len(entries) < total:
        raise ValueError(f"Scopus returned {len(entries)} of {total} papers")
    return entries


def crossref(doi):
    try:
        url = "https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="")
        return json.loads(http_get(url))["message"]
    except (OSError, ValueError, KeyError) as error:
        warn(f"Crossref has no usable record for {doi} ({error})")
        return {}


def arxiv(**params):
    """Return [(id, category, title)] from the arXiv API."""
    atom = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
    try:
        feed = ET.fromstring(http_get(
            "https://export.arxiv.org/api/query?" + urllib.parse.urlencode(params)))
    except (OSError, ET.ParseError) as error:
        warn(f"arXiv lookup failed ({error})")
        return []
    found = []
    for entry in feed.findall("a:entry", atom):
        identifier = entry.findtext("a:id", "", atom).split("/abs/")[-1]
        category = entry.find("x:primary_category", atom)
        found.append((re.sub(r"v\d+$", "", identifier),
                      "" if category is None else category.get("term"),
                      entry.findtext("a:title", "", atom)))
    return found


def find_arxiv(title, record, preprints):
    for item in preprints:
        if key(item["title"]) == key(title):
            return item["arxiv"], item["arxiv_category"]
    for link in record.get("relation", {}).get("has-preprint", []):
        if link.get("id-type") == "arxiv":
            for identifier, category, _ in arxiv(id_list=link["id"]):
                return identifier, category
    words = " ".join(re.findall(r"[A-Za-z]{3,}", plain(title))[:10])
    for identifier, category, other in arxiv(
            search_query=f"ti:({words}) AND au:{ME.split()[0]}", max_results=5):
        if difflib.SequenceMatcher(None, key(title), key(other)).ratio() > 0.9:
            return identifier, category
    return None


def citation(entry):
    volume = entry.get("prism:volume", "")
    if entry.get("prism:issueIdentifier"):
        volume += f"({entry['prism:issueIdentifier']})"
    pages = entry.get("prism:pageRange")
    if pages and "-" in pages:
        pages = "pp. " + pages.replace("-", "–")
    parts = [entry.get("prism:publicationName"), entry.get("prism:coverDate", "")[:4],
             volume, pages or entry.get("article-number")]
    return ", ".join(p for p in parts if p)


def refresh(old, overrides, preprints, api_key):
    """Build a new scopus.json value from a live query."""
    entries = fetch_scopus(api_key)
    known = {p["doi"].lower(): p for p in old["publications"] if p.get("doi")}
    counts = sorted((int(e.get("citedby-count") or 0) for e in entries), reverse=True)
    publications = []
    for entry in entries:
        title = plain(entry.get("dc:title", ""))
        if entry.get("prism:aggregationType") != "Journal" or entry.get("subtype") == "er":
            warn(f"Not a journal paper, left out of the list: {title}")
            continue
        doi = entry.get("prism:doi", "")
        cached = known.get(doi.lower(), {})
        paper = {"doi": doi, "title": title,
                 "first_author": entry.get("dc:creator", ""),
                 "citation": citation(entry), "date": entry.get("prism:coverDate", "")}
        fixed = overrides.get(doi.lower(), {})
        for name in ("author_count", "arxiv", "arxiv_category"):
            if name in cached:
                paper[name] = cached[name]
        needs = [n for n in ("author_count", "arxiv") if n not in paper and n not in fixed]
        # An override without an arXiv id means there is none, so do not search.
        if fixed:
            needs = [n for n in needs if n != "arxiv"]
        if needs:
            record = crossref(doi) if doi else {}
            # Crossref lists collaborations as authors too; only people have a family name.
            people = [a for a in record.get("author", []) if a.get("family")]
            if "author_count" in needs and people:
                paper["author_count"] = len(people)
            if "arxiv" in needs:
                match = find_arxiv(title, record, preprints)
                if match:
                    paper["arxiv"], paper["arxiv_category"] = match
        publications.append(paper)
    if len(publications) < len(old["publications"]):
        warn(f"Scopus now lists {len(publications)} journal papers, "
             f"it was {len(old['publications'])}")
    return {
        "retrieved": dt.date.today().isoformat(),
        "metrics": {
            "documents": len(publications),
            "citations": sum(counts),
            "h_index": sum(c >= rank for rank, c in enumerate(counts, 1)),
        },
        "publications": sorted(publications, key=lambda p: (p["date"], p["doi"]),
                               reverse=True),
    }


# ----------------------------------------------------------------- Rendering

def date_range(start, end):
    a, b = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    if b < a:
        raise ValueError(f"end date {end} is before start date {start}")
    left, right = f"{MONTHS[a.month - 1][:3]} {a.day}", f"{MONTHS[b.month - 1][:3]} {b.day}"
    if a == b:
        return f"{left}, {a.year}"
    if a.year != b.year:
        return f"{left}, {a.year} - {right}, {b.year}"
    if a.month != b.month:
        return f"{left} - {right}, {a.year}"
    return f"{left}-{b.day}, {a.year}"


def table(heading, rows, gap):
    """A numbered list in the CV's style, newest first."""
    if not rows:
        return ""
    lines = [rf"  \textcolor{{color1}}{{\textbf{{{heading}:}}}}", r"  \vspace{-0.5cm}", "",
             r"  \cvitem{}{\small\hspace{-1cm}", r"    \begin{longtable}{rp{0.3cm}p{15.8cm}}"]
    for number, row in zip(range(len(rows), 0, -1), rows):
        lines.append(rf"      \textbf{{{number}.}} & & " + "\n      \\newline{}\n      ".join(row))
        lines += [rf"      \vspace{{{gap}}}\\", "      %"]
    return "\n".join(lines + [r"    \end{longtable}", "  }"])


def authors(first, count):
    if count == 1:
        return rf"\textbf{{{ME}}}."
    total = f"{count} authors" if count else ""
    if first.startswith(ME.split()[0]):
        return rf"\textbf{{{first}}}, et al." + (f" ({total})." if total else "")
    return rf"{first}, et al. ({total + ' ' if total else ''}incl. \textbf{{{ME}}})."


def arxiv_link(paper):
    label = f"arXiv:{paper['arxiv']}"
    if paper.get("arxiv_category"):
        label += f" [{paper['arxiv_category']}]"
    return rf"\href{{https://doi.org/10.48550/arXiv.{paper['arxiv']}}}{{{label}}}."


def render_metrics(scopus):
    m, day = scopus["metrics"], dt.date.fromisoformat(scopus["retrieved"])
    return "\n".join([
        rf"  \cvitem{{Publications}}{{{m['documents']} publications in peer-reviewed "
        rf"international journals, with {m['citations']} citations}}",
        rf"  \cvitem{{h-index}}{{{m['h_index']}}}",
        rf"  {{\scriptsize Source: Scopus, {MONTHS[day.month - 1]} {day.year}}}"])


def render_publications(scopus, overrides, preprints):
    papers = []
    for paper in scopus["publications"]:
        # Overrides are LaTeX already; everything from Scopus is plain text.
        text = {k: escape(v) if k in ("title", "first_author", "citation") else v
                for k, v in paper.items()}
        papers.append({**text, **overrides.get(paper.get("doi", "").lower(), {})})
    papers.sort(key=lambda p: p["date"], reverse=True)
    rows = []
    for p in papers:
        doi = p["doi"].replace("%", r"\%").replace("#", r"\#")
        links = rf"\href{{https://doi.org/{doi}}}{{{p['citation']}}}." if doi else p["citation"] + "."
        if p.get("arxiv"):
            links += "\n      " + arxiv_link(p)
        rows.append([rf"\textit{{{p['title']}}}.", authors(p["first_author"], p.get("author_count")), links])
    published = {p.get("arxiv") for p in papers}
    waiting = [[rf"\textit{{{p['title']}}}.", authors(p["first_author"], p["author_count"]), arxiv_link(p)]
               for p in preprints if p["arxiv"] not in published]
    blocks = [table("Journal papers", rows, "0.09cm"),
              table("Preprints (submitted)", waiting, "0.09cm")]
    return "\n\n".join(b for b in blocks if b)


def render_presentations(items):
    blocks = []
    for kind, heading in (("talk", "Talks"), ("poster", "Posters")):
        chosen = sorted((i for i in items if i["type"] == kind),
                        key=lambda i: i["start"], reverse=True)
        blocks.append(table(heading, [
            [rf"\textit{{{escape(i['event'])}}}, {escape(i['city'])}, {escape(i['country'])}, "
             rf"{date_range(i['start'], i['end'])}."] for i in chosen], "0.05cm"))
    return "\n\n".join(b for b in blocks if b)


def render_awards(items):
    if not items:
        return ""
    lines = [r"  \section{Awards}"]
    for i in sorted(items, key=lambda i: i["date"], reverse=True):
        day = dt.date.fromisoformat(i["date"])
        place = f"{escape(i['city'])}, {escape(i['country'])}"
        prize = f"Prize: {escape(i['prize'])}" if i.get("prize") else ""
        lines += ["", rf"  \cventry{{{MONTHS[day.month - 1][:3]} {day.year}}}{{{escape(i['title'])}}}"
                      rf"{{{escape(i['event'])}}}{{{place}}}{{}}{{{prize}}}"]
    return "\n".join(lines)


def check(name, items, required):
    for number, item in enumerate(items, 1):
        missing = [f for f in required if not str(item.get(f, "")).strip()]
        if missing:
            raise ValueError(f"data/{name}, entry {number}: missing {', '.join(missing)}")
        if "type" in required and item["type"] not in ("talk", "poster"):
            raise ValueError(f"data/{name}, entry {number}: type must be talk or poster")


def replace_block(text, name, body):
    pattern = re.compile(rf"(^[ \t]*% BEGIN AUTO: {name}\b[^\n]*\n).*?(^[ \t]*% END AUTO: {name}\b)",
                         re.S | re.M)
    text, count = pattern.subn(lambda m: m[1] + (body + "\n" if body else "") + m[2], text)
    if count != 1:
        raise ValueError(f"cv.tex must contain exactly one AUTO block named {name}, found {count}")
    return text


def main():
    overrides, preprints = load("overrides.json"), load("preprints.json")
    presentations, awards = load("presentations.json"), load("awards.json")
    check("presentations.json", presentations, ("type", "event", "city", "country", "start", "end"))
    check("awards.json", awards, ("title", "event", "city", "country", "date"))

    scopus, changed = load("scopus.json"), False
    api_key = os.environ.get("SCOPUS_API_KEY")
    if "--offline" in sys.argv:
        pass
    elif not api_key:
        warn(f"SCOPUS_API_KEY is not set, using the data saved on {scopus['retrieved']}")
    else:
        try:
            new = refresh(scopus, overrides, preprints, api_key)
            changed = any(new[k] != scopus[k] for k in ("metrics", "publications"))
            scopus = new
            save("scopus.json", scopus)
        except (OSError, ValueError, KeyError) as error:
            detail = ""
            if isinstance(error, urllib.error.HTTPError) and error.code in (401, 403):
                detail = ": the key was refused, or it has no access from this network"
            warn(f"Scopus failed ({error}){detail}. Using the data saved on {scopus['retrieved']}")

    text = CV.read_text(encoding="utf-8")
    text = replace_block(text, "metrics", render_metrics(scopus))
    text = replace_block(text, "awards", render_awards(awards))
    text = replace_block(text, "publications", render_publications(scopus, overrides, preprints))
    text = replace_block(text, "presentations", render_presentations(presentations))
    CV.write_text(text, encoding="utf-8")

    print(f"cv.tex updated. Scopus data changed: {'yes' if changed else 'no'}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            output.write(f"scopus_changed={'true' if changed else 'false'}\n")


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        sys.exit(f"error: {error}")
