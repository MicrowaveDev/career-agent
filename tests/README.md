# Tests

The application and its tests use Python's standard library. Run from the repository root:

```sh
python -m unittest discover -s tests -t .
python -m unittest discover -s tests/unit -t .
python -m unittest discover -s tests/integration -t .
python -m unittest tests.integration.test_messages
```

- `unit/`: isolated parsers, matching, rendering, evidence quality and archive components. No subprocesses.
- `integration/`: application workflows through `cli.main()` or the application API, plus a small set of real CLI/benchmark subprocess boundaries.
- `fixtures/html.py`: synthetic HTML shared by tests. No real contact information.
- `helpers.py`: temporary registries/CVs, contact factory, plain company-review fixture and immutable CLI results. `CLIResult.stdout/stderr` are the original streams; `.data` exposes decoded JSON without modifying those streams.

`tests/__init__.py` installs a temporary candidate configuration **before importing application modules**. It overrides an inherited CAREER_AGENT_CONFIG for the test process and restores it at exit. Child processes inherit the sandbox configuration. Do not import career_agent.contacts/career_agent.settings before importing tests in a custom runner. A regression test poisons the inherited config path and rejects any attempt to open it.

Use a test fixture object or RegistryTestCase/HTMLTestCase for shared setup; never call another TestCase's setUp manually or borrow its lifecycle methods. Fixture seeding writes synthetic pre-existing records directly to the temporary registry. Application mutations go through the real application code. Only test CLI startup/streams/exit codes/stdin in subprocesses; keep a timeout on each child process.

There is no pytest dependency. Optional development style checks:

```sh
python -m pip install -r requirements-dev.txt
ruff check career_agent contacts.py benchmark.py tests
ruff format --check career_agent contacts.py benchmark.py tests
```

GitHub Actions runs the complete suite on Python 3.9, 3.12 and 3.13, with a separate style job. Runtime code does not require Ruff.
