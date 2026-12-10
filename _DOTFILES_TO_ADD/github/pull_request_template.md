## Summary

Describe what this PR changes and why.

## Type of change

- [ ] Bug fix
- [ ] Feature
- [ ] Docs
- [ ] Release / packaging
- [ ] Refactor / cleanup

## Safety / scope

- [ ] Keeps edits non-destructive (original timeline not edited directly; destructive paths require explicit apply/confirmation).
- [ ] No secrets, personal footage, or local-only paths committed.
- [ ] User-facing behavior/docs updated if needed.

## Testing

- [ ] `uvx ruff format --check omcut_resolve.py tests`
- [ ] `uvx ruff check omcut_resolve.py tests`
- [ ] `python3 -m py_compile omcut_resolve.py`
- [ ] `python3 -m unittest discover -s tests -t . -q`

## Release impact (if applicable)

- [ ] Version bumped (`pyproject.toml` / `omcut_resolve.py`)
- [ ] `CHANGELOG.md` updated
- [ ] macOS DMG built and attached for release (`scripts/build_dmg.sh`)
- [ ] Release notes include platform/safety/known limitations
