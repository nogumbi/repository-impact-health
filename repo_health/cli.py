"""Command line: harvest, find-reuse, report, serve."""

from __future__ import annotations

import argparse
import json
import logging
import sys

from .container import SOURCE_FACTORIES, Container
from .coverage import coverage
from .harvesting.service import harvest
from .rules import summarise


def cmd_harvest(c: Container, args: argparse.Namespace) -> int:
    result = harvest(c.harvester(), c.classifier, c.storage, c.settings.sample_file, use_sample=args.sample)
    note = f" (live harvest failed: {result.error})" if result.error else ""
    print(f"Stored {result.count} records from the {result.source} source{note}.")
    return 0


def cmd_find_reuse(c: Container, args: argparse.Namespace) -> int:
    from .reuse.finder import ReuseFinder

    records = c.storage.records()
    if not records:
        print("No records yet. Run 'repo-health harvest' first.", file=sys.stderr)
        return 1
    sources = c.sources(args.sources.split(","), args.max_requests, wait=args.wait)
    other = json.loads(c.storage.meta().get("other_handles", "{}"))
    report = ReuseFinder(sources, c.storage, c.reuse_settings, progress=print).run(records, other)
    for s, src in zip(report.sources, sources):
        status = "complete" if s.complete else f"stopped early: {s.stopped_reason}"
        print(
            f"{s.source}: {s.evidence} pieces of evidence; identifiers searched for {s.identifier_searched} "
            f"records, titles for {s.title_searched} of {s.title_eligible}; "
            f"{src.network_queries} new queries, {src.cached_queries} cached; {status}"
        )
    if args.write_findings:
        from pathlib import Path

        from .findings import findings_markdown, write_findings
        from .reports import ReportService

        reports = ReportService(c.storage, c.engine, c.rules, c.classifier)
        harvested = (c.storage.meta().get("harvested_at") or "")[:10]
        write_findings(Path(args.write_findings), findings_markdown(reports, harvested))
        print(f"Updated the findings section of {args.write_findings}.")
    return 0


def cmd_report(c: Container, args: argparse.Namespace) -> int:
    records = c.storage.records()
    healths = c.engine.evaluate_all(records)
    summary = summarise(healths, c.rules)
    evidence = c.storage.evidence()
    meta = c.storage.meta()
    reuse = json.loads(meta.get("reuse_report", "{}"))
    with_evidence = {e.handle for e in evidence}
    high = {e.handle for e in evidence if e.confidence == "high"}
    cov = coverage(records, c.classifier.labels())
    out = {
        "records": len(records),
        "records_source": meta.get("records_source"),
        "harvested_at": meta.get("harvested_at"),
        "reuse": {
            "resources_with_evidence": len(with_evidence),
            "percent": round(100 * len(with_evidence) / len(records), 1) if records else 0,
            "resources_with_high_confidence": len(high),
            "evidence_items": len(evidence),
            "distinct_works": len({e.work_id for e in evidence}),
            "repository_mentions": len(reuse.get("repository_mentions", [])),
            "sources": reuse.get("sources", []),
        },
        "metadata": {
            "average_score": summary.average_score,
            "mandatory_complete_percent": summary.mandatory_complete_percent,
            "top_gaps": [(f.label, f.count, f.percent) for f in summary.failures[:6]],
        },
        "coverage": {
            "languages": cov.languages,
            "gaps": [(g.language_name, g.type_label, g.count, g.best_language, g.best_count) for g in cov.gaps[:6]],
        },
    }
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def cmd_findings(c: Container, args: argparse.Namespace) -> int:
    from pathlib import Path

    from .findings import findings_markdown, write_findings
    from .reports import ReportService

    reports = ReportService(c.storage, c.engine, c.rules, c.classifier)
    harvested = (c.storage.meta().get("harvested_at") or "")[:10]
    markdown = findings_markdown(reports, harvested)
    if args.write:
        write_findings(Path(args.write), markdown)
        print(f"Updated the findings section of {args.write}.")
    else:
        print(markdown)
    return 0


def cmd_serve(c: Container, args: argparse.Namespace) -> int:
    import uvicorn

    from .api.app import create_app

    uvicorn.run(create_app(c), host=args.host, port=args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="repo-health", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("harvest", help="Harvest repository records over OAI-PMH")
    p.add_argument("--sample", action="store_true", help="Load the saved 50 record sample instead")
    p.set_defaults(fn=cmd_harvest)

    p = sub.add_parser("find-reuse", help="Search OpenAlex and Crossref for evidence of reuse")
    p.add_argument("--sources", default=",".join(SOURCE_FACTORIES), help="Comma separated sources")
    p.add_argument("--max-requests", type=int, default=None, help="New requests allowed per source (default: no cap)")
    p.add_argument("--wait", action="store_true",
                   help="When OpenAlex's daily budget is used up, wait for it to reset and continue")
    p.add_argument("--write-findings", metavar="README", help="Regenerate this README's findings section at the end")
    p.set_defaults(fn=cmd_find_reuse)

    p = sub.add_parser("report", help="Print the headline numbers as JSON")
    p.set_defaults(fn=cmd_report)

    p = sub.add_parser("findings", help="Print the README findings section (or --write it)")
    p.add_argument("--write", metavar="README", help="Replace the findings section in this file")
    p.set_defaults(fn=cmd_findings)

    p = sub.add_parser("serve", help="Run the API and dashboard")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(fn=cmd_serve)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return args.fn(Container(), args)


if __name__ == "__main__":
    sys.exit(main())
