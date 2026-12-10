# Contributing to OMCut

Thanks for helping. OMCut is an early alpha, so small, focused pull requests are
the easiest to review.

## Development setup

```bash
git clone https://github.com/atomnis2/OriginalMotion.git
cd OriginalMotion
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Run the checks before opening a pull request:

```bash
ruff format .
ruff check .
python -m unittest discover -s tests -t . -v
```

## What to work on

- Bugs with a clear reproduction on macOS Apple Silicon + Resolve Studio.
- Parsing and safety fixes that keep the engine deterministic.
- Documentation, recipes, and examples.
- Cross-platform work is welcome, but keep it behind a provider or path layer
  so the macOS alpha keeps working.

Please avoid drive-by rewrites of the GUI or the prompt schema. Open an issue
first for anything large.

## Pull request checklist

- [ ] `ruff format` and `ruff check` pass.
- [ ] Unit tests pass.
- [ ] New behavior has a test or a clear manual verification note.
- [ ] The timeline is never edited without a duplicate; destructive paths stay
      behind `--apply` and `--yes`.
- [ ] No secrets, footage, or personal project files are committed.
- [ ] Docs/README/changelog updated when user-facing behavior changes.

## Releases

Releases must follow [docs/RELEASING.md](docs/RELEASING.md). Every macOS release
must include a branded `.dmg` asset (not just GitHub source archives).

## Commit messages

Use a short imperative subject line, for example `fix: clamp trims to timeline
range`. Keep unrelated changes in separate commits.
