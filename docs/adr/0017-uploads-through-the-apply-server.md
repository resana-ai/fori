# 17. Document uploads go through the apply server

- Status: accepted
- Date: 2026-10-22

## Context

Applicants send documents (national ID, health card) from cheap phones. The usual pattern is a
signed URL that the browser uploads to directly, which needs JavaScript.

## Decision

The `/d/<token>` page has a plain file form. Its server action checks the type (JPEG, PNG, HEIC,
PDF), asks the API for a Core `files` upload URL for that item, and streams the bytes there
(`bodySizeLimit` 12 MB). Files are scanned by Core before anyone sees them; an infected file asks
for the document again (`test_an_infected_document_asks_for_it_again`). The page opens only on a
device verified with an SMS code, because a forwarded SMS link must not expose documents.

## Consequences

Uploads work without JavaScript; the apply pods carry the upload bandwidth (bounded by the size
limit and the HPA). Moving to direct uploads later only changes the page.
