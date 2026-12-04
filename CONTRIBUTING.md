# Contributing

Career Agent is a Python 3.9+ CLI using only the standard library at runtime. Run it from a checkout; package installation is not required. Application code is in `career_agent/`, command parsing and response formatting in `career_agent/cli.py`. Root `contacts.py` and `benchmark.py` are stable entry points used by generated argv.

## Development checks

```sh
python -m venv .venv
# Activate the environment using your shell's usual command.
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -t .
ruff check career_agent contacts.py benchmark.py tests
ruff format --check career_agent contacts.py benchmark.py tests
```

To format changes, run `ruff format career_agent contacts.py benchmark.py tests`. CI runs the same style checks and tests on Python 3.9, 3.12 and 3.13. Fix a bug with a focused regression test; avoid tests that simply repeat implementation details.

## Data and behavior

Use synthetic fixtures under `tests/fixtures/` and temporary files from `tests/helpers.py`. Test configuration must be isolated before application imports. Never use real config, contacts, messages, CVs, saved HTML or company evidence in tests or pull requests. The root Git allowlist intentionally ignores new files: explicitly allowlist new public source/documentation files when needed, without weakening private-data rules.

Keep imports free of candidate-file reads. Validate configuration and operation inputs before writes. Preserve the CLI JSON envelope, stdout/stderr separation, exit codes, exact generated argv, first-send timestamps and atomic registry replacement. Imports and reviews must not generate messages or record sends. Browser/network transport is outside this project's workflow; HTML remains untrusted local evidence.

Prefer small changes to the existing package over new frameworks or abstraction layers. Describe the concrete problem, resulting behavior and validation in pull requests. Follow [AGENTS.md](AGENTS.md) for independent HTML-review rules. Report bugs with synthetic reproduction steps and redacted errors; do not attach personal registries or profiles.

Contributions use the project's [MIT license](LICENSE).
