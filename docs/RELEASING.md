# Releasing OMCut

This checklist is the release standard. **Every macOS release must be complete and
GitHub-ready before it is published.**

## Non‑negotiable rules

- **Always ship a branded macOS `.dmg` asset.** GitHub auto source zip/tar.gz are not enough.
- The DMG must contain a clickable `OMCut.app` (bundle id `com.originalmotion.omcut`,
  icon, versioned Info.plist) and an `/Applications` link. No raw source-only DMG.
- No secrets, personal footage, local paths, or `.env.local` in commits/release assets.
- Release notes must be honest about platform/support/alpha limitations.

## Pre-release checklist (must pass)

### Code / quality
- [ ] Working tree clean; intended commits only.
- [ ] `uvx ruff format --check omcut_resolve.py tests`
- [ ] `uvx ruff check omcut_resolve.py tests`
- [ ] `python3 -m py_compile omcut_resolve.py`
- [ ] `python3 -m unittest discover -s tests -t . -q`
- [ ] CI is green on `main`.

### Version / docs
- [ ] Bump version in `pyproject.toml` and `omcut_resolve.py` (`__version__` / CLI version).
- [ ] Update `CHANGELOG.md` with the release date and user-facing changes.
- [ ] Update `README.md` if install/usage/UI/download changed.
- [ ] Update screenshots/logo/assets when UI/branding changed.
- [ ] Confirm `LICENSE`, `SECURITY.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md` are present/accurate.

### Build / package (macOS)
- [ ] Build DMG:
  ```bash
  ./scripts/build_dmg.sh <version>
  ```
  Output: `dist/OMCut-<version>-macOS-AppleSilicon.dmg`
- [ ] Verify DMG contains `OMCut.app` + `/Applications` link.
- [ ] Verify app metadata: bundle id `com.originalmotion.omcut`, name, icon, version.
- [ ] Smoke test: mount DMG, drag/click app, GUI launches.
- [ ] Note alpha limits in release notes (ad-hoc signed/not notarized; Python/MLX bootstrap unless a self-contained signed build is shipped).

### Git / GitHub release
- [ ] Commit release-ready changes with clear message.
- [ ] Create annotated tag: `git tag -a v<version> -m "OMCut v<version>"`
- [ ] Push `main` and tag.
- [ ] Create/publish GitHub Release for the tag.
- [ ] **Attach the `.dmg` asset** to the GitHub Release.
- [ ] Release notes include: highlights, install/download, platform support, safety notes, known limitations, and checksums if appropriate.
- [ ] Confirm release page shows DMG + source archives.

### Post-release verification (GitHub-complete)
- [ ] README renders correctly on GitHub (images/badges/links).
- [ ] Actions/CI passing for the release commit.
- [ ] Release assets downloadable and named correctly.
- [ ] No secrets/personal files in repo or assets.
- [ ] Issues/PR templates, security policy, code of conduct, license visible in repo.
- [ ] Repo metadata set (description, homepage, topics).

## Automation

`.github/workflows/release-dmg.yml` builds and attaches a DMG when a release/tag is
published (or on manual dispatch). If creating a release via the GitHub UI, wait for
the workflow and confirm the `.dmg` appears in Assets.

## Current DMG format (alpha)

The DMG contains a clickable `OMCut.app` bundle (`com.originalmotion.omcut`, icon,
versioned Info.plist) plus an `/Applications` symlink. The app launches the OMCut GUI.

Current alpha limitations (be explicit in notes):
- Launcher is ad-hoc signed (no Apple Developer ID / notarization in-repo). Gatekeeper
  may require first-run right-click → Open until notarized releases are set up.
- The app bootstraps a local Python venv and installs MLX deps on first launch; it is
  not yet a fully self-contained compiled binary.

Do not ship a raw source-only DMG. Always ship the branded `.app` DMG.
