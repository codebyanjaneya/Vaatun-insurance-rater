# Third-party notices

This project is an **independent submission to the Vaatun "Insurance Rater Agent" recruitment challenge**. It is not
an official Vaatun product and is not endorsed by Vaatun or by any insurer named in the challenge material.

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
