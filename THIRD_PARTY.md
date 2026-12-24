# Third-party software in the Coilmin image

All of it may be used commercially. Each package keeps its own licence text: Python packages in their `*.dist-info` folders inside the image, the
PDF fonts in `server/coilmin_server/fonts/OFL.txt`, the web packages in `web/public/licences.txt`, which the server hands out as `/licences.txt`. The base image `python:3.13-slim-bookworm` adds Python and Debian packages under their own licences.

Some of those Debian packages, such as bash and coreutils, are under the GPL. They are separate programs, so this does not change the licence of Coilmin itself.
But whoever hands the finished image to a customer passes these programs on too, and has to keep their licence texts (`/usr/share/doc` in the image) and offer their
source, which Debian publishes at [snapshot.debian.org](https://snapshot.debian.org). A customer who builds the image from `docker/Dockerfile` gets them from Debian directly.

## Python

| Package | Version | Licence |
|---|---|---|
| annotated-doc | 0.0.7 | MIT |
| annotated-types | 0.8.0 | MIT |
| anyio | 4.16.0 | MIT |
| charset-normalizer | 3.5.3 | MIT |
| click | 8.5.1 | BSD-3-Clause |
| et_xmlfile | 2.0.0 | MIT License |
| fastapi | 0.168.4 | MIT |
| h11 | 0.16.0 | MIT License |
| highspy | 1.16.1 | MIT |
| idna | 3.22 | BSD-3-Clause |
| llvmlite | 0.50.0 | BSD-2-Clause AND Apache-2.0 WITH LLVM-exception |
| numba | 0.68.1 | BSD License |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| openpyxl | 3.1.5 | MIT License |
| opentelemetry-api | 1.46.2 | Apache-2.0 |
| pillow | 13.0.0 | MIT-CMU |
| pydantic | 2.14.4 | MIT |
| pydantic_core | 2.50.5 | MIT |
| python-multipart | 0.0.37 | Apache-2.0 |
| reportlab | 5.2.0 | BSD License |
| starlette | 1.11.2 | BSD-3-Clause |
| typing-inspection | 0.4.5 | MIT |
| typing_extensions | 4.16.0 | PSF-2.0 |
| uvicorn | 0.58.0 | BSD-3-Clause |

## Web pages

| Package | Version | Licence |
|---|---|---|
| react, react-dom | 19.3.1 | MIT |
| scheduler | 0.28.0 | MIT |
| Be Vietnam Pro (@fontsource) | 5.3.1 | OFL-1.1 |
| IBM Plex Sans, IBM Plex Sans Condensed (@fontsource) | 5.3.1 | OFL-1.1 |

The PDF font "Coilmin Condensed" is a modified version of IBM Plex Sans Condensed, renamed as its licence requires.

## Data, not shipped

`benchmarks/public.py` works with instances by Soto-Sánchez and others, [doi:10.5281/zenodo.14601246](https://doi.org/10.5281/zenodo.14601246),
CC BY 4.0. You download them yourself. The demo data in `samples/` is made up by `samples/make.py`.
