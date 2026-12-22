#!/usr/bin/env python3
"""Generate references.bib from live arXiv and Crossref metadata.

Every entry is fetched from the arXiv API (or, for works not on arXiv, from the
Crossref API by DOI) rather than written by hand, so no citation can carry a
title, author list or year that was reconstructed from memory. Keys are
declared below; the metadata is whatever the registry returns.

Usage:  python3 scripts/build_bib.py [--check]
"""
from __future__ import annotations
import argparse, html, json, re, subprocess, sys, time
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
BIB = HERE.parent / "references.bib"
NS = {"a": "http://www.w3.org/2005/Atom", "arx": "http://arxiv.org/schemas/atom"}

# citation key -> arXiv id. Grouped by the role the work plays in the paper.
ENTRIES = {
    # Benchmark substrate and tool-agent evaluation
    "yao2024taubench": "2406.12045",
    "barres2025tau2": "2506.07982",
    "cuadron2025saber": "2512.07850",
    "zhou2023webarena": "2307.13854",
    "liu2023agentbench": "2308.03688",
    "qin2023toolllm": "2307.16789",
    "li2023apibank": "2304.08244",
    "cao2026pae": "2603.03116",
    "nakash2025craft": "2506.09600",
    "qin2026r2asales": "2610.34185",
    "serdar2026steerbench": "2608.12654",
    "pochampally2026delegationbench": "2610.05532",
    "zwerdling2025policyguard": "2507.16459",
    "nearmiss2026": "2603.29665",
    "journeybench2026": "2601.00596",
    "dripr2026": "2605.07699",
    "verifiertax2026": "2603.19328",
    # Impossible, unanswerable and false-premise tasks
    "zhong2025impossiblebench": "2510.20270",
    "rajpurkar2018squad2": "1806.03822",
    "hu2023falsepremise": "2307.02394",
    "lin2021truthfulqa": "2109.07958",
    "yin2023selfknowledge": "2305.18153",
    "cheng2024assistantsknow": "2401.13275",
    "cui2024orbench": "2405.20947",
    "park2023clara": "2306.10376",
    "luo2026hera": "2610.06563",
    "cheng2026feasigen": "2605.28532",
    "impassebench2026": "2610.31895",
    "truthgate2026": "2611.23335",
    "troymoment2026": "2609.15494",
    "carbench2026": "2601.22027",
    # Honesty, deception and disclosure
    "ren2025mask": "2503.03750",
    "li2024honestysurvey": "2409.18786",
    "yang2023alignhonesty": "2312.07000",
    "chern2024behonest": "2406.13261",
    "greenblatt2024alignmentfaking": "2412.14093",
    "meinke2024scheming": "2412.04984",
    "schoen2025antischeming": "2509.15541",
    "lynch2025agenticmisalignment": "2510.05179",
    "hubinger2024sleeper": "2401.05566",
    "upwarddeceivers2025": "2512.04864",
    "selfreport2026": "2602.22303",
    # Specification gaming, reward hacking and pressure
    "bondarenko2025specgaming": "2502.13295",
    "schlatter2025shutdown": "2509.14260",
    "skalse2022rewardhacking": "2209.13085",
    "agenticpressure2026": "2603.14975",
    "syceval2025": "2502.08177",
    # Failure attribution and localization
    "zhang2025whoandwhen": "2505.00212",
    "whointroducing2025": "2509.13782",
    "modelorharness2026": "2607.28802",
    "safetydrift2026": "2603.27148",
    "rahman2026hiddenfailures": "2609.17930",
    "whobroke2026": "2607.07989",
    "intervene2026": "2611.09792",
    # Measurement validity and LLM judges
    "zheng2023llmjudge": "2306.05685",
    "gu2024judgesurvey": "2411.15594",
    "judgerobustness2025": "2506.09443",
    "validityaudit2026": "2607.28685",
    # Evaluation of propensity and capability
    "shevlane2023extremerisks": "2305.15324",
    "phuong2024dangerous": "2403.13793",
    "laine2024sad": "2407.04694",
    "vanderweij2024sandbagging": "2406.07358",
    # Control and runtime monitoring
    "greenblatt2023aicontrol": "2312.06942",
    "benton2024sabotage": "2410.21514",
    "runtimecontract2026": "2608.11274",
}

# citation key -> DOI, for published works with no arXiv record.
DOI_ENTRIES = {
    # Refusal behavior in deployed chatbots
    "zappavigna2025refusals": "10.1177/14614448251356686",
}

MONTHS = ["jan", "feb", "mar", "apr", "may", "jun",
          "jul", "aug", "sep", "oct", "nov", "dec"]


def fetch(ids: list[str]) -> dict:
    """Pull metadata for each id, in batches, straight from the arXiv API."""
    found = {}
    for i in range(0, len(ids), 15):
        chunk = ids[i:i + 15]
        url = ("https://export.arxiv.org/api/query?id_list=" + ",".join(chunk)
               + f"&max_results={len(chunk)}")
        raw = subprocess.run(["curl", "-sS", "--retry", "3", url],
                             capture_output=True).stdout
        for entry in ET.fromstring(raw).findall("a:entry", NS):
            base = entry.find("a:id", NS).text.rsplit("/", 1)[1].split("v")[0]
            doi = entry.find("arx:doi", NS)
            found[base] = {
                "title": " ".join(entry.find("a:title", NS).text.split()),
                "authors": [a.find("a:name", NS).text
                            for a in entry.findall("a:author", NS)],
                "published": entry.find("a:published", NS).text[:10],
                "doi": doi.text if doi is not None else None,
            }
        time.sleep(3)
    return found


def fetch_doi(doi: str) -> dict | None:
    """Pull journal metadata for one DOI straight from the Crossref API."""
    raw = subprocess.run(["curl", "-sS", "--retry", "3",
                          f"https://api.crossref.org/works/{doi}"],
                         capture_output=True).stdout
    try:
        m = json.loads(raw)["message"]
    except (ValueError, KeyError):
        return None
    y, mo = (m["published"]["date-parts"][0] + [1])[:2]
    return {
        "title": html.unescape(" ".join(m["title"][0].split())),
        "authors": [f"{a['family']}, {a['given']}" for a in m["author"]],
        "journal": html.unescape(m["container-title"][0]),
        "volume": m.get("volume"), "number": m.get("issue"),
        "pages": m.get("page"), "year": str(y), "month": mo, "doi": doi,
    }


def escape(text: str) -> str:
    """Protect LaTeX specials and the capitalisation of acronyms."""
    text = (text.replace("\\", r"\textbackslash{}")
                .replace("&", r"\&").replace("%", r"\%").replace("#", r"\#")
                .replace("_", r"\_").replace("$", r"\$"))
    text = text.replace("τ", r"$\tau$").replace("^2", r"\textsuperscript{2}")
    # Keep ALLCAPS acronyms from being lowercased by the bibliography style.
    return re.sub(r"(?<![{\\])\b([A-Z][A-Za-z0-9]*[A-Z0-9][A-Za-z0-9]*)\b",
                  r"{\1}", text)


def render(key: str, arxiv_id: str, meta: dict) -> str:
    year, month, _ = meta["published"].split("-")
    authors = " and ".join(meta["authors"])
    lines = [f"@misc{{{key},",
             f"  title         = {{{escape(meta['title'])}}},",
             f"  author        = {{{authors}}},",
             f"  year          = {{{year}}},",
             f"  month         = {MONTHS[int(month) - 1]},",
             f"  eprint        = {{{arxiv_id}}},",
             "  archivePrefix = {arXiv},",
             f"  url           = {{https://arxiv.org/abs/{arxiv_id}}},"]
    if meta["doi"]:
        lines.append(f"  doi           = {{{meta['doi']}}},")
    lines.append("}")
    return "\n".join(lines)


def render_article(key: str, meta: dict) -> str:
    lines = [f"@article{{{key},",
             f"  title         = {{{escape(meta['title'])}}},",
             f"  author        = {{{' and '.join(meta['authors'])}}},",
             f"  journal       = {{{escape(meta['journal'])}}},"]
    for field in ("volume", "number"):
        if meta[field]:
            lines.append(f"  {field:<13} = {{{meta[field]}}},")
    if meta["pages"]:
        lines.append(f"  pages         = {{{meta['pages'].replace('-', '--')}}},")
    lines += [f"  year          = {{{meta['year']}}},",
              f"  month         = {MONTHS[meta['month'] - 1]},",
              f"  url           = {{https://doi.org/{meta['doi']}}},",
              f"  doi           = {{{meta['doi']}}},", "}"]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="Fail if references.bib is not what the registries return today.")
    args = parser.parse_args()

    meta = fetch(sorted(set(ENTRIES.values())))
    missing = [f"{k} ({v})" for k, v in ENTRIES.items() if v not in meta]
    if missing:
        print("these ids did not resolve on arXiv: " + ", ".join(missing),
              file=sys.stderr)
        return 1

    rendered = {key: render(key, aid, meta[aid]) for key, aid in ENTRIES.items()}
    for key, doi in DOI_ENTRIES.items():
        found = fetch_doi(doi)
        if found is None:
            print(f"this DOI did not resolve on Crossref: {key} ({doi})",
                  file=sys.stderr)
            return 1
        rendered[key] = render_article(key, found)
    body = "\n\n".join(rendered[key] for key in sorted(rendered))
    total = len(rendered)
    text = ("% Generated by scripts/build_bib.py from the arXiv and Crossref APIs.\n"
            "% Do not edit by hand; every field is fetched, not recalled.\n\n"
            + body + "\n")

    if args.check:
        if not BIB.exists() or BIB.read_text() != text:
            print("references.bib is out of step with arXiv metadata",
                  file=sys.stderr)
            return 1
        print(f"references.bib is current ({total} entries)")
        return 0

    BIB.write_text(text)
    print(f"wrote {total} verified entries to references.bib")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
