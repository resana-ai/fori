# 16. QR posters are rendered in the API as SVG

- Status: accepted
- Date: 2026-10-22

## Context

The doc renders posters with `POST /platform/v1/documents/render`.

## Decision

The API builds the poster SVG itself (`services/posters.py`: segno for the QR, no network, no
external fonts) in colour and in black and white for cheap printers, with only public data — title,
branch, pay line and the tracking link. A PDF still goes through Core `documents` when asked for.

## Consequences

Posters work offline and in the local stack, and a branch manager can print one immediately. Core
`documents` remains the path for branded PDFs.
