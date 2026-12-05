# Security policy

reportpdf is built to read untrusted PDFs, so reports of inputs that break
its guarantees are welcome.

## Reporting a vulnerability

Report privately through GitHub:
[Security → Report a vulnerability](https://github.com/mknigh7/reportpdf/security/advisories/new).
Please do not open a public issue. Include a sample PDF if you can, or a
description of how to build one.

Only the latest release is supported.

## In scope

- A limit in `reportpdf.Limits` that does not hold, or a stage that takes
  time or memory far out of proportion to the input.
- An exception other than `reportpdf.Error` or `ValueError` escaping the
  library.
- Document text, file names or passwords appearing in exception messages.
- The library touching the network, the file system (other than reading
  the input path) or other processes.

## Out of scope

Crashes and memory exhaustion inside PDFium itself. The README asks
callers to run conversions of untrusted input in a child process with
memory and time limits for this reason. Report PDFium bugs upstream to
[PDFium](https://pdfium.googlesource.com/pdfium/) or
[pypdfium2](https://github.com/pypdfium2-team/pypdfium2).
