# Releasing the agent image to GHCR

Pushing a git tag runs [`.github/workflows/release.yml`](../.github/workflows/release.yml),
which publishes a multi-arch (`linux/amd64` + `linux/arm64`) image to
`ghcr.io/aftership/hermes-agent`:

```bash
git tag v0.1.0
git push origin v0.1.0
```

Each architecture builds on a native runner (`ubuntu-24.04` and
`ubuntu-24.04-arm`) and is pushed by digest, so no per-architecture tags
clutter the package listing; a final job joins the two digests into one
manifest list. Tags produced for `v0.1.0`: `v0.1.0`, `0.1`, `latest`. A manual
`workflow_dispatch` off a branch produces `sha-<full>` only and cannot move
`latest`.

Layer caches are kept per architecture at `:cache-amd64` / `:cache-arm64` in
the same package. They live in the registry rather than the GitHub Actions
cache because the image is over 5GB and tag pushes are rare — a `gha` entry
would usually be evicted before the next release could reuse it.

Pull a specific architecture with `--platform`:

```bash
docker pull --platform linux/arm64 ghcr.io/aftership/hermes-agent:v0.1.0
```

## Relationship to `docker.yml`

`docker.yml` builds the image on pull requests, runs `tests/docker/` against
it, and publishes to Docker Hub as `nousresearch/hermes-agent`. Its build and
publish jobs are gated on `github.repository == 'NousResearch/hermes-agent'`,
so in this fork they never run and release images previously had to be built
by hand (amd64 only). `release.yml` is this fork's own publish path: it fires
only on tag pushes, so the two workflows never contend for the same run.

The release job reuses `docker-lint.yml` (hadolint + shellcheck) before
building, but does not run the Docker integration suite — that lane already
covers every pull request into this fork.

## Notes

- The `ubuntu-24.04-arm` runner label requires a GitHub Team or Enterprise plan
  on a private repository.
- Every tag push is treated as a release (the trigger is `tags: ['**']`), and a
  tag that isn't semver simply skips the `{{major}}.{{minor}}` tag while still
  producing its own name plus `latest`.
- Deployments that pull from Artifact Registry are unchanged; pointing them at
  GHCR needs an image pull secret on the cluster side and is a separate
  decision.
