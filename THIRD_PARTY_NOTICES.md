# Licensing and third-party notices

This project is an **independent submission to the Vaatun "Insurance Rater Agent" recruitment challenge**. It is not
an official Vaatun product and is not endorsed by Vaatun or by any insurer named in the challenge material.

## What is licensed under the AGPL

The independently developed application source in this repository (backend, worker, extraction, rating engine,
frontend, scripts, migrations, tests and documentation written for this project) is licensed under the
**GNU Affero General Public License v3.0 only** ([`LICENSE`](LICENSE), SPDX `AGPL-3.0-only`).

Not covered by that licence:

- **Third-party dependencies** (below): each keeps its own licence.
- **Supplied challenge material**: the insurer commission grids, the synthetic sample policy PDFs, the challenge
  text and the bundle manifest. They are not in this repository, are provided to deployments separately, and are
  not owned or licensed by this project.
- **Excerpts of that material that appear in the repository**, solely to document and test results for the
  challenge evaluation: grid locations, labels, footnote wording and rate values cited in
  `docs/sample-analyses/`, in test expectations and fixtures (`tests/fixtures/`, test assertions), and in short
  quoted strings that the grid adapters match (`rater/insurers/`); facts and short quotes from the synthetic sample
  policies in the same places. Rights in these excerpts remain with their owners. This project claims no ownership of
  them and can grant no rights in them; the AGPL grant covers this project's own work only and places no
  additional restriction on it.

## Vendored file

| File | Origin | Licence |
|---|---|---|
| `web/public/pdf.worker.min.mjs` | pdf.js worker from `pdfjs-dist` 6.5.438 (Mozilla), byte-identical to the npm package | Apache License 2.0 — full text in [`licenses/pdfjs-dist-LICENSE.txt`](licenses/pdfjs-dist-LICENSE.txt); the file's own licence header is kept intact |

## Runtime dependencies (installed by the package managers, not redistributed in this repository)

Python (`pyproject.toml`):

| Package | Licence | Note |
|---|---|---|
| PyMuPDF | **GNU AGPL-3.0** (or Artifex commercial licence) | Used by the API (upload validation) and the worker (page rendering). Under AGPL-3.0 §13, users interacting with a network service that runs it must be able to obtain the corresponding source code; the source of this application is provided through its repository. A public or commercial deployment must keep the source available under AGPL-compatible terms, obtain a commercial licence, or replace PyMuPDF. |
| psycopg, psycopg-pool | LGPL-3.0 | Used unmodified as libraries |
| pdfplumber, pdfminer.six, openpyxl, pydantic, fastapi, PyJWT, onnxruntime | MIT | |
| rapidocr_onnxruntime, opencv-python, groq, python-multipart | Apache-2.0 | |
| uvicorn, starlette, httpx | BSD-3-Clause | |
| numpy | BSD-3-Clause and others | |
| cryptography | Apache-2.0 or BSD-3-Clause | |

JavaScript (`web/package.json`): next, react, react-dom, @supabase/ssr, @supabase/supabase-js, @base-ui/react,
shadcn, tw-animate-css, cn (MIT); class-variance-authority, pdfjs-dist (Apache-2.0); lucide-react (ISC).

## Challenge material (not in this repository)

The insurer commission grids and the synthetic sample policies belong to the challenge bundle supplied by Vaatun.
They are **not** included in this repository and are provided to deployments privately. Documentation in `docs/`
cites grid locations and short values to explain individual results.
