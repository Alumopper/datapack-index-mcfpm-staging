# Mcfpm import operations

The `approved-import.yml` workflow is intentionally split into an unprivileged audit job and a protected publish job. Keep the following repository configuration in place before adding the `approved-import` label to an Issue.

## Labels

Create these labels before enabling the workflow:

- `approved-import` — administrator-only trigger.
- `mcfpm-audited` — a frozen candidate is waiting for Environment approval.
- `mcfpm-audit-failed` — the source or form failed audit.
- `mcfpm-publish-failed` — the approved candidate failed publication.
- `mcfpm-published` — Nexus publication completed.

## `nexus-production` Environment

Configure required reviewers for the `nexus-production` Environment. The reviewers are the administrators who are allowed to make the final redistribution and coordinate decision. Add these Environment secrets:

- `NEXUS_USERNAME`
- `NEXUS_PASSWORD`

Add these repository variables so the unprivileged audit job can read the pinned CLI identity without entering the protected Environment:

- `MCFPM_RELEASE_REPOSITORY`, normally `Alumopper/Mcfpm`
- `MCFPM_RELEASE_VERSION`, for example `0.1.0`
- `MCFPM_RELEASE_SHA256`, the SHA-256 of the exact `mcfpm-${MCFPM_RELEASE_VERSION}-linux.zip` Release asset

Private staging repositories whose plan does not support required reviewers may set `MCFPM_AUDIT_ONLY=true`. That repository variable skips the publish job after a successful audit. Do not set it in production.

Add these Environment variables:

- `NEXUS_REPOSITORY_URL`, normally `https://nexus.mcfpp.top/repository/maven-releases/`
- `NEXUS_REPOSITORY_NAME`, normally `maven-releases`

The audit job reads only the fixed Mcfpm release version and checksum. It never receives Nexus credentials. The publish job references `nexus-production`, so GitHub holds it at the Environment gate before making Environment secrets available.

The workflow checks out `master` explicitly and does not execute the Issue body as shell source. Issue values are parsed into JSON and passed to Mcfpm as an argv array by the checked-in Node runner.

Mcfpm publication accepts Minecraft data packs and resource packs only. Mods remain static catalog entries: the Issue form has no mod option, and the legacy audit and publisher both reject entries marked `contentType: mod` or tagged `模组`/`mod`.

The legacy DaBSu migration is the sole `rootPack` exception. Its official archive contains an overlay with another `pack.mcmeta`, so Mcfpm first audits that pinned release asset through the overlay selector. `McfpmRootCandidate.java` then verifies the independently downloaded bytes against both the manifest SHA-256 and Mcfpm's source hash before freezing the root data pack. This helper requires JDK 17, available through `JAVA_HOME_17_X64` on GitHub-hosted runners.

The legacy Simple NPC 1.1.0 release has one upstream syntax error: its two `pack.description` components are missing a separating comma. `McfpmSimpleNpcCandidate.java` accepts only that exact repository, release asset, package identity, size, and SHA-256. It replaces only the reviewed `pack.mcmeta`, then uses Mcfpm's ZIP verifier and candidate codec before the no-secret audit can pass. This narrow migration exception does not apply to Issue submissions or any other package.

### Compiled MCFPP libraries

Submit with `mcfpp submit` and inspect the source commit, license and package
identity in the dedicated **MCFPP library** issue. The release must be public.
Create the **approved-library** label once if needed. Add it to an issue as a repository administrator. Do not use
`approved-import` (the Wheel pipeline). The job verifies the actor, binds the
tag to the reported commit, verifies the descriptor and payload bytes and the
library's internal identity, then freezes the Maven-layout artifact. It never
builds or loads contributor code and does not use Nexus credentials.

Review the artifact from the audit run. On that run, choose **Review deployments**
and approve `nexus-production`. The publish job uses the same Nexus repository
variables and secrets as the Mcfpm import workflow. It uses that run's frozen
descriptor, classified ZIP and generated POM, and reads them back to verify
publication. Nexus manages Maven metadata. If the version exists with identical
files, publication succeeds without another upload. A fresh project can install
the published version with `mcfpp add`.

Set `MCFPM_AUDIT_ONLY=true` to keep the audit artifact without starting the publish
job. For a directory-backed test registry, the frozen layout can be served over HTTP.

This queue accepts no executable plugin artifacts. A provider that needs to
run in the compiler must use an explicitly signed/trusted JVM plugin channel.
An approved issue authorizes review/staging, not replacing an existing
published version or silently granting execution trust.
