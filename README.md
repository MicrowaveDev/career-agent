# Career Agent

A local-first CLI for agent-assisted career outreach: saved HTML, independent profile review, CV selection, priorities, and message drafts. Python 3.9+, standard library only.

**No browser automation or message sending.** You save HTML yourself; the tool never reads active tabs, executes page scripts, fetches profiles or sends invitations.

## Repository layout

- `career_agent/`: application implementation; `cli.py` owns argument parsing, response envelopes and agent handoffs.
- `contacts.py`, `benchmark.py`: thin CLI entry points; existing commands stay the same.
- `tests/`: unit and integration suites with synthetic fixtures.
- `inbox/`, `resumes/`, `reports/`: local HTML, CVs and generated evidence.
- `config.json`, `messages.local.json`, `contacts.json`: ignored local configuration, drafts and registry.

Keep implementation inside `career_agent/`, using relative imports. Data paths resolve from the repository root, independently of the current working directory. Running the CLI does not require installing a package.

## Setup

```sh
git clone https://github.com/MicrowaveDev/career-agent.git
cd career-agent
cp config.example.json config.json
python3 contacts.py setup
python3 contacts.py help
```

Run `python3 contacts.py setup` to see missing data and the absolute path to [ONBOARDING.md](ONBOARDING.md). The agent follows that file to request your CV(s), goals and message examples, then fills private configuration and drafts from what you provide. One supplied CV is enough; remove unused resume entries from config.json. No message JSON or personal outreach text is shipped. `messages_file` selects an ignored local JSON (by default messages.local.json next to config.json); its schema is in [MESSAGES.md](MESSAGES.md). A developer can explicitly opt a chosen message file into Git by changing .gitignore.

Edit the ignored `config.json` with your own candidate details, preferences and local CV paths. Put PDF/Markdown CVs in `resumes/`, or configure absolute paths. Four CV codes are supported: `bn` (backend), `fr` (frontend/full-stack), `pr` (application architecture), `ai` (AI applications/developer tools). The legacy `am` code maps to `pr`.

Save profiles as `.html`/`.htm` directly in **`inbox/` at the repository root**. Keep the optional browser-created `*_files` directory beside its HTML. MHTML and archives are not supported.

There is no registry to initialize manually. A missing `contacts.json` is treated as empty; the first successful import creates it atomically. Read-only commands and malformed HTML do not create it. Invalid existing JSON is rejected rather than overwritten. `--registry FILE` chooses a different local registry. There is no daily import cap.

## Working with an agent

The CLI does not call an AI model or create agents. Use an agent environment that can read local HTML/PDF/text files, run argv with stdin, and delegate work to an independent reviewer with a fresh context. If your environment cannot spawn subagents, open a separate clean chat with the same local-file/tool access and give it the generated task file. A separate company analyst is needed only for unclear HR scope when company HTML was supplied. One agent should write the registry at a time.

A complete interaction looks like this:

1. Ask the primary agent to read AGENTS.md and run `python3 contacts.py setup`. It follows ONBOARDING.md for missing CVs, goals or drafts.
2. Save a profile as `inbox/person.html`, then ask the primary agent to prepare it for independent review. It runs `python3 contacts.py profile inbox/person.html --export-review reports/person-review --summary`.
3. Pass the returned `data.review_package.task_file` to a new reviewer context: “Read this task file and all referenced local evidence. Make your own decision, fill review.json and run its exact apply_argv once. Do not generate messages or mark sends.” For unclear HR scope with company evidence, that reviewer delegates the company assessment to another independent context first.
4. Return the reviewer's apply result to the primary agent. An approved import already includes priority; `python3 contacts.py top --limit 10` obtains the queue.
5. Request a draft for a selected profile. The agent runs `message URL` and returns the text and CV link. You send it yourself. A send record is made only under the explicit bookkeeping rules described below.

`setup` reports missing local materials. Malformed configuration returns `invalid_config` with the field and instruction path, before any registry writes; `help` remains available to repair it.

## Import and independent review

```sh
python3 contacts.py profile inbox/person.html --export-review reports/person-review --summary
# Optional identity check and user-supplied company/careers HTML:
python3 contacts.py profile inbox/person.html --url https://www.linkedin.com/in/example/ \
  --company-html inbox/company.html --export-review reports/another-review --summary
```

Give the returned `review_package.task_file` to an independent agent with clean context. The package includes full evidence, schema, decision template and an exact apply argv. The reviewer chooses role (`hr`, `developer`, `founder`), CV, company, approved/skipped and priority (1 highest through 5 lowest). The dispatcher does not approve its own collection.

The reviewer applies `save-profile --review-file` once. The CLI validates all rows/fields before saving profile, decision and priority. HR scope must be explicit; unclear scope plus supplied company HTML requires a separate company-analysis agent. No company HTML means unknown evidence, not permission to browse or invent vacancies. See [AGENTS.md](AGENTS.md).

Saved HTML is partial historical evidence. Missing/collapsed sections remain unknown; parsing time is not a LinkedIn visit. URL comes from page metadata or an explicit known --url; conflicting identities stop import. Scripts/styles/templates are ignored and external resources are never loaded.

After a reviewed import, the HTML, companion resources and related JSON move to `inbox/archive/<sha256>/`. Original source metadata is retained; `html_archive` gives the archived path. A changed source, symlink or conflict is never overwritten. If archiving fails, the contact is already saved; retry only the returned `archive-html` command. Company HTML is reusable and is not automatically moved. An explicitly requested sent-profile refresh uses `--refresh-sent` with the independent review; send history is preserved.

For technical pending imports, `collect inbox/person.html --role hr --resume fr` combines extraction and saving; it does not replace the independent review workflow. `save-profiles` supports local offline manifests for historical imports.

## Find, queue, and draft

```sh
python3 contacts.py find "Alice Example" "Bob Sample"
python3 contacts.py find --names "Alice Example,Bob Sample"
python3 contacts.py find '["Alice Example", "Bob Sample"]'
python3 contacts.py find --names-file names.json
python3 contacts.py get https://www.linkedin.com/in/example/
python3 contacts.py top --limit 10
python3 contacts.py message https://www.linkedin.com/in/example/
python3 contacts.py message https://www.linkedin.com/in/example/ --short
```

`find` reports full, possible, ambiguous and missing name matches, ignoring case/diacritics/punctuation and handling initials. Names never prove identity; URLs are not guessed. Quote JSON as a single shell argument (zsh can interpret unquoted brackets as globs).

`top` ranks approved unsent contacts by stored priority/rank, excludes already contacted companies, and returns at most one person per company. `list` also hides company-contacted peers by default. Use `list --include-contacted-companies` for complete audits or `list --company-contacted` for covered colleagues. `find`/`get` always inspect the whole registry.

If old approved records lack priorities, export `priority --export reports/priorities` and give its task file to an independent reviewer. Priority changes don't modify relevance, role/CV or sends. Legacy pending batches can use `review-batch --export reports/batch`; normal new HTML uses single-profile independent review.

An explicit user decision can skip a contact without HTML:

```sh
python3 contacts.py skip https://www.linkedin.com/in/example/ --name "Alice Example" --reason "User decision"
```

## Messages and send history

Each configured CV has full and short variants for hr, developer and founder contacts. Personal drafts live in the ignored messages file described in [MESSAGES.md](MESSAGES.md); no templates containing candidate claims are shipped. Personalization comes from the ignored configuration. Full drafts include the local PDF link; short drafts are at most 300 body characters and never claim a CV is attached. Long personalization is reduced without cutting sentences.

Drafting is read-only. `message URL --mark-sent` is an explicit bookkeeping option for users who choose to count a draft request as a send record; source is `message_request`, not verified delivery. `mark-sent URL` records user-confirmed sending. Both preserve the first date and derive company-contacted peer markers, not personal sends for colleagues. No command transmits a message.

`message URL --rewrite` can rephrase a previously requested draft without changing its request date; it cannot combine with --mark-sent or bypass other gates. `--short --rewrite` changes format without a new send. Actual sending remains the user's responsibility.

## Input and output contract

Positional URL aliases work for get/message/add/update/review/mark-sent/skip/archive-html. A single positional file is allowed for profile/collect/save-profile/company-enrich. Do not mix it with the corresponding named input. `--registry` may appear before or after a command; conflicting paths are rejected. Action modes such as --apply and --export stay explicit.

JSON input flags accept `FILE` or `-` for stdin, with at most one stdin consumer per invocation. HTML inputs must be actual local paths for provenance/hash verification. Abbreviated flags are rejected (e.g. --mark never silently means --mark-sent).

Results use `{ok, code, message, data, next_action}`; success goes to stdout, errors to stderr. `help`, `message --text` and `review-batch --format agent` are text exceptions. Follow exact argv returned by the tool. Never automatically repeat a failed mutation. `quota` remains diagnostic only (`enabled=false`).

## Local benchmarks

```sh
python3 benchmark.py init reports/run
python3 benchmark.py run reports/run extract -- profile inbox/person.html --export-review reports/review --summary
# Run import/review operations through the same harness; then:
python3 benchmark.py finish reports/run --expected-new 1
```

The harness logs time, operations, phase marks, independent review completion, local extraction freshness and evidence coverage. It doesn't operate tabs or measure live LinkedIn freshness. Logs contain local personal evidence and stay ignored.

## Tests

```sh
python -m unittest discover -s tests -t .
python -m unittest discover -s tests/unit -t .
python -m unittest discover -s tests/integration -t .
```

The stdlib unittest suite is organized into `tests/unit`, `tests/integration`, shared helpers and synthetic HTML fixtures. Configuration is isolated before importing the application; test subprocesses inherit temporary settings. Most workflows run in-process, with real subprocess checks retained for CLI/benchmark boundaries. See [tests/README.md](tests/README.md).

GitHub Actions runs tests on Python 3.9, 3.12 and 3.13. Optional Ruff checks are declared in requirements-dev.txt and pyproject.toml; neither the application nor the tests require third-party packages to run.

The root .gitignore uses an explicit engine/documentation/test allowlist: new root files are private by default. No personal registry, messages, HTML, resumes, configuration or generated reports are tracked. `.gitignore` protects the normal local locations; inspect `git diff --cached` before publishing changes.

## Contributing and license

See [CONTRIBUTING.md](CONTRIBUTING.md) for development checks, synthetic fixtures and pull-request conventions. Licensed under [MIT](LICENSE).
