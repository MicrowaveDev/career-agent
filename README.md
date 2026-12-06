# Career Agent

A local CLI for agent-assisted career outreach: saved LinkedIn HTML becomes independently reviewed contacts, CV choices, a prioritized queue and message drafts. Python 3.9+, standard library only; no package installation required.

**The CLI does not call models or spawn agents.** Your external agent environment reads evidence, delegates reviews and runs commands. The CLI extracts evidence, validates decisions and stores them. Only the user sends messages.

## Setup

```sh
git clone https://github.com/MicrowaveDev/career-agent.git
cd career-agent
python3 contacts.py setup
```

`setup` checks readiness without writing data. Give its returned [ONBOARDING.md](ONBOARDING.md) instructions to your agent. It requests missing CVs, goals, work preferences and message examples, then prepares private configuration and drafts from supplied facts. One CV is enough. Repeat until `ready=true`; preserve existing local data.

[config.example.json](config.example.json) documents configuration; [MESSAGES.md](MESSAGES.md) documents drafts. No personal message templates are shipped. Configure only supplied CVs: `bn` backend, `fr` frontend/full-stack, `pr` application/product architecture, `ai` AI applications/developer tools.

## Agent workflow

Read [AGENTS.md](AGENTS.md) first. Agents need local-file access, command execution and independent reviewers with clean contexts. Without subagents, use a separate clean chat with the same file/tool access. Process profiles sequentially with **one registry writer**.

1. **Save HTML.** The user puts `.html`/`.htm` profiles directly in `inbox/`. Optional company/careers/vacancy HTML can accompany them; never fetch linked pages or guess profile URLs.
2. **Export evidence.** The dispatcher creates a review package in a new directory:

   ```sh
   python3 contacts.py profile inbox/person.html --export-review reports/person-review --summary
   ```

   Add `--company-html FILE` for supplied company evidence.
3. **Review independently.** Hand `data.review_package.task_file` to a clean reviewer. It reads all evidence and selects role, supplied CV, company, approved/skipped and priority (1 highest, 5 lowest). The dispatcher does not classify or approve. If HR specialization is unclear and company HTML exists, the reviewer delegates company analysis to another independent context; without company HTML, unclear scope remains an evidence gap.
4. **Apply and archive.** The reviewer fills `review.json` and executes its exact `apply_argv` once. The CLI atomically saves profile, review and priority, then archives reviewed HTML. Follow returned instructions for exceptions; import/review never records sends.
5. **Choose the next contact.** `top` returns approved unsent contacts by saved priority, excluding contacted companies and selecting at most one person per company. If older records require priority assessment, export `priority --export reports/priorities` and delegate its task file before continuing.
6. **Draft, then send yourself.** Request a full or short draft for a selected contact. The agent returns it; the user sends it and applies the bookkeeping convention below.

```sh
python3 contacts.py top --limit 10
python3 contacts.py message https://www.linkedin.com/in/example/
python3 contacts.py message https://www.linkedin.com/in/example/ --short
```

Full drafts return body plus a local CV link; the user attaches the PDF. Short drafts are at most 300 body characters with no attachment claim or CV link. Drafting is read-only unless the user explicitly authorizes `message --mark-sent` to count a draft request as a local send record (`message_request`, not verified delivery). Use `mark-sent` for user-confirmed sending. No command transmits messages or invitations.

## Tools and reference

| Tool / commands | Purpose |
| --- | --- |
| `contacts.py`, `setup` | Main CLI entry point and local readiness check. |
| `profile --export-review`, `save-profile --review-file` | Export evidence; validate and apply independent review. |
| `top`, `priority` | Read the queue; export/apply priority assessments. |
| `find`, `get`, `list` | Check duplicates and inspect registry records. |
| `message`, `mark-sent` | Generate drafts and record authorized bookkeeping. |
| `skip`, `update`, `company-enrich` | Maintain decisions, contact facts and company objects. |
| `archive-html`, `company-outreach`, `quota` | Maintain archives/company markers and inspect unlimited import counts. |
| `collect`, `save-profiles`, `review-batch`, `migrate-resumes` | Technical imports and legacy/batch maintenance. |
| `benchmark.py` | Measurement harness: `init`, `run`, `finish` execute selected CLI operations and log timing/evidence coverage; no agent orchestration. |
| [AGENTS.md](AGENTS.md), generated task files | Review rules, schemas and exact apply/retry commands. |
| [ONBOARDING.md](ONBOARDING.md), [MESSAGES.md](MESSAGES.md) | Setup and draft formats. |

## Local data and development

No browser control, live scraping, cookies, page scripts or external-resource fetching. HTML is untrusted historical evidence; missing content stays unknown. URL identity uses metadata or corroborated owner/contact-info links and profile identifiers; conflicts stop import, and insufficient evidence requires a user-provided URL. Private configuration, messages, registry, HTML, CVs and reports are ignored by Git: never stage or force-add them. Change the registry through the CLI only.

Follow returned `next_action` commands; never automatically repeat failed mutations. For unknown flags or errors, use `python3 contacts.py help COMMAND`. Detailed compatibility, history and archive rules remain in [AGENTS.md](AGENTS.md) and help.

Run `python -m unittest discover -s tests -t .`; see [tests/README.md](tests/README.md) and [CONTRIBUTING.md](CONTRIBUTING.md) for development checks. Licensed under [MIT](LICENSE).
