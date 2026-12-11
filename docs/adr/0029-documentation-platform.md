# ADR 0029: Documentation platform (Jekyll vs MkDocs Material)

## Status

Proposed (DEX-41). The migration has not started. It needs a local build and a verified
Pages deployment (see Consequences).

## Context

The site is built from `docs/` by Jekyll, using the `minima` theme, Antness CSS
(`assets/css/antness.css`, `_includes/head.html`) and `jekyll-relative-links`. It is
published by `.github/workflows/docs-pages.yml` (pinned actions) at the custom domain
described in [PUBLISHING.md](../PUBLISHING.md).

The documentation now includes generated references (CLI, MCP, configuration, feature
matrix), around twenty guides, and the architecture and qualification records. DEX-42
asks for persistent navigation, search, a per-page table of contents, copyable code,
and visible version indicators.

## Comparison

| Criterion | Jekyll + minima (current) | MkDocs Material |
|---|---|---|
| Navigation | `header_pages` top links only, with no section tree | Declared `nav` tree, tabs, sections, breadcrumbs, previous/next |
| Search | None in minima | Built-in client-side search (lunr), offline |
| Accessibility | Basic theme; contrast already tuned by Antness CSS | Keyboard navigation and skip links; palette configurable to the Antness colors |
| Versioning | None | `mike` plugin (separate branch); optional |
| Markdown compatibility | kramdown; relative `.md` links via plugin | Python-Markdown plus extensions. Existing relative `.md` links resolve natively. Liquid is not supported: `index.md` has 16 `{{ '/page.html' \| relative_url }}` links that must become relative links |
| Code snippets | Highlighting only | Copy button, annotations, tabs |
| Reference generation | Generated Markdown works unchanged | Same, and generated pages can be listed in `nav` |
| Build complexity | Ruby toolchain, or only in CI (no local build on the maintainer host) | One Python dev dependency group, runnable with `uv run mkdocs build --strict`, consistent with the SDK toolchain |
| Maintenance | Theme customization through overrides of `_includes` | `extra_css` and theme overrides; no Ruby |
| Licensing | Jekyll MIT, minima MIT | MkDocs BSD-2-Clause, Material MIT |
| GitHub Pages | Native Jekyll action (current) | Build `site/`, then the same `upload-pages-artifact` and `deploy-pages` steps |

## Decision

Adopt MkDocs Material, because it removes concrete gaps and is not chosen for
appearance: no search, no navigation tree, no local build. The migration runs in stages,
and each stage is merged only when its checks pass:

1. Add a `docs` dependency group (mkdocs, mkdocs-material), locked in `uv.lock` after a
   license review.
2. Add `mkdocs.yml` with `docs_dir: docs` and `use_directory_urls: false`. That second
   setting keeps every `page.md` published as `page.html`, so existing URLs do not
   change. Rewrite the Liquid `relative_url` links in `index.md` as relative links. Copy `CNAME` and the Antness CSS through `extra_css`, using the approved
   palette. Do not regenerate the logo or the Unicode banner. Exclude `README.md` and
   maintainer-only folders, as `_config.yml` does today.
3. Add a `nav` following the DEX-42 structure. Run `mkdocs build --strict` and
   `scripts/check_docs.py` in CI on pull requests.
4. Switch `docs-pages.yml` from `jekyll-build-pages` to the MkDocs build. The upload and
   deploy steps, permissions and custom domain stay the same. Keep the Jekyll files
   until one deployment is verified, then remove them.

DNS settings are not changed at any stage.

## Consequences

- Until stage 4 is verified, the Jekyll site remains the published site. No URL changes
  before then.
- Stages 1–3 need `mkdocs-material` to be installable. It was not available in the
  offline package cache on the assessment host, so no MkDocs build has been run yet.
- Versioned docs (`mike`) are deferred until there is more than one released version.
