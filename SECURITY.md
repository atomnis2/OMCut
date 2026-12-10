# Security policy

## Supported versions

OMCut is an alpha. Only the latest release on `main` is supported with security
fixes.

## Reporting a vulnerability

Please **do not** open a public issue for a security problem.

Use GitHub's private vulnerability reporting:
<https://github.com/atomnis2/OriginalMotion/security/advisories/new>

Include:

- the OMCut version and how you installed it,
- your OS, Python, Resolve, and model,
- a minimal reproduction, and
- what an attacker could do with the issue.

You can expect an initial response within a few days. This is a volunteer
project, so please allow reasonable time before public disclosure.

## Scope and threat model

OMCut runs locally and has no server, account, or telemetry. The main risks are:

- **Prompt injection from footage or transcripts.** Text on screen or in
  subtitles can be read by the model. Treat model output as untrusted: review
  the plan before applying it.
- **Timeline damage.** `plan` is read-only. `run --apply` writes only to a
  duplicate timeline, and non-interactive shells must pass `--yes`.
- **Model downloads.** Weights come from Hugging Face on first run. Check the
  model card and pin a revision if you need reproducibility. Set
  `HF_HUB_OFFLINE=1` after the model is cached.
- **Local file access.** The app reads Resolve project data through Resolve's
  scripting API. It does not scan your filesystem.

Out of scope: vulnerabilities in DaVinci Resolve, macOS, Python, MLX, or the
downloaded model weights. Report those to the respective project.
