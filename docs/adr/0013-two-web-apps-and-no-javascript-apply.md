# 13. Two web apps on two hosts; apply works without JavaScript

- Status: accepted
- Date: 2026-10-22

## Context

The doc names `fori-apply` (public, SSR, "works without JavaScript", ISR + CDN for ad pages) and
`fori-manager` (the branch PWA and the HQ console). The template ships one Next.js app.

## Decision

- `apps/manager` is the signed-in console on the product host (`fori.resana.ai`, API under `/api`).
- `apps/apply` is a separate Next.js app on its own short host (`kar.resana.ai`) for ads, QR
  landings, the apply flow, the applicant portal and SMS links (`/c`, `/w`, `/o`, `/d`). It has no
  sign-in and calls only `/v1/public/*`.
- Every form in `apply` is a plain HTML form posting to a server action that redirects back with
  `?notice=` or `?error=`; nothing needs client JavaScript. Phone proofs and device tokens live in
  `httpOnly` cookies.
- Pages render per request (Cache Components with Suspense boundaries) instead of ISR; the API sets
  `Cache-Control` on public ads so the CDN can cache them for a minute.

## Consequences

Separate budgets and scaling for the public side (3–16 replicas) and the console; a short host for
posters and SMS. Two images to build (CI's matrix covers both). Closed or paused ads are visible
immediately without cache invalidation hooks.

Because the page shell streams before the ad is looked up, an unknown ad, QR or tracking link
answers `200` with the not-found page and `<meta name="robots" content="noindex">` rather than a
`404` status: search engines drop it, and closed ads keep explaining themselves with nearby
openings. A true `404` would need the proxy to ask the API about every ad view, the busiest path
of the product.
