"""Export the newest extraction/reprocess result of each supplied sample policy from the hosted database, in the
format scripts/make_sample_analyses.py reads (docs/extraction-results/<policy>.json; that folder stays private).

    # on the server, as the service user (reads DATABASE_URL from the env file; never prints it):
    sudo -u vaatun /opt/vaatun/venv/bin/python scripts/export_hosted_results.py --env-file /etc/vaatun/api.env \
        --owner-email reviewer@example.com --out /tmp/results
    # copy /tmp/results/*.json to docs/extraction-results/ on your machine, then:  python scripts/make_sample_analyses.py

Read-only. Picks, per sample file name, the newest analysis with source 'extraction' or 'reprocess' (never a
clarification: those mix in user answers) for the given account, and refuses to write a file when none exists.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

NAMES = ["pvt-car-satp-go-digit", "pvt-car-satp-tata-aig", "pvt-car-comprehensive-hdfc-ergo",
         "pvt-car-comprehensive-reliance"]


def read_env(path: str) -> dict:
    out = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--env-file", required=True)
    ap.add_argument("--owner-email", required=True, help="the account that uploaded the four samples")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    import psycopg
    url = read_env(a.env_file).get("DATABASE_URL")
    if not url:
        print("DATABASE_URL not found in the env file")
        return 2
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    missing = []
    with psycopg.connect(url, connect_timeout=15) as c:
        for name in NAMES:
            row = c.execute(
                "select a.result, a.source, a.created_at, a.model from public.analyses a "
                "join public.documents d on d.id = a.document_id join public.profiles p on p.user_id = d.owner_id "
                "where d.filename = %s and p.email = %s and a.source in ('extraction', 'reprocess') "
                "order by a.created_at desc limit 1", (f"{name}.pdf", a.owner_email)).fetchone()
            if not row:
                missing.append(name)
                continue
            result, source, created, model = row
            (out / f"{name}.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"{name}: {source} {created:%Y-%m-%d %H:%M} UTC, model {model}, status {result['rating']['status']}")
    if missing:
        print("no extraction/reprocess analysis found for:", ", ".join(missing))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
