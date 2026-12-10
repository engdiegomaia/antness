# Release workflow

The PyPI workflow is manual only. It checks out an existing version tag, verifies
that the tag matches the package version, builds the source and wheel distributions,
records their SHA-256 hashes, and makes them available as a short-lived GitHub Actions
artifact. The `publish_to_pypi` input defaults to `false`; no tag push, pull request,
merge, or default workflow dispatch triggers publication. The privileged publish job
rechecks the build job's hashes before invoking PyPI's publisher.

Before the first publish:

1. Create the `pypi` GitHub environment and require a trusted maintainer's approval
   for deployments. Set its custom deployment branch policy to exactly `v*`. Run
   the workflow from the same existing version tag selected in its `tag` input.
   Before the publish job, the workflow checks through the GitHub API that the
   environment exists, has at least one required reviewer, and allows only the
   `v*` pattern. It fails closed if any of these protections is missing.
2. Configure a PyPI trusted publisher for this repository, workflow file
   `.github/workflows/release.yml`, and environment `pypi`.
3. Confirm the package metadata and release tag, then manually dispatch **Publish
   Antness SDK** for that existing tag. Set `publish_to_pypi` to `true` only when
   publication is explicitly authorized. The protected environment approval is an
   additional required gate.

The build job only uploads a short-lived GitHub Actions artifact. The publisher
job uses PyPI's OIDC trusted publishing and does not require a long-lived API token.
The workflow has not been dispatched as part of the REL-08 implementation; no
distribution has been published.
