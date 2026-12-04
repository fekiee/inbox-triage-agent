# inbox-triage-agent
Human-in-the-loop AI agent that triages and cleans promotional email from an Outlook.com inbox using Microsoft Graph and Claude.

## Development

```bash
uv sync                      # install dependencies (exact versions from uv.lock)
uv run pre-commit install    # run ruff and hygiene checks on every commit
uv run pytest                # tests
uv run ruff check . && uv run ruff format --check .   # lint
uv run mypy                  # type check (strict)
```

### Continuous integration

Every pull request runs `.github/workflows/ci.yml`: `uv sync --locked`, ruff (lint + format), mypy (strict) and pytest.

### Branch protection on `main`

Configured in **Settings → Branches → Branch protection rules** (or **Rulesets**) for `main`:

- Require a pull request before merging (no direct pushes)
- Require status checks to pass: **Lint, types and tests**
- Require branches to be up to date before merging
