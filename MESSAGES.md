# Message variants

No message JSON is shipped. Personal drafts are ignored by Git by default. A developer may explicitly opt a chosen file into version control by adjusting .gitignore; onboarding must never do this automatically.

Create `messages.local.json` using this shape for each configured CV and each contact role (`hr`, `developer`, `founder`):

```json
{
  "hr": {
    "fr": {"subject": null, "body": null, "short_body": null}
  },
  "developer": {
    "fr": {"subject": null, "body": null, "short_body": null}
  },
  "founder": {
    "fr": {"subject": null, "body": null, "short_body": null}
  }
}
```

This is a schema example, not ready content. Replace fr with the supplied CV code(s) and fill drafts from the user's materials.

Run `python3 contacts.py setup` to check local readiness. Missing CVs, candidate details or drafts return an absolute `instructions_file` pointing to [ONBOARDING.md](ONBOARDING.md). The agent requests materials and fills the ignored `config.json` and `messages.local.json` from them. Configure `messages_file` relative to config.json (absolute paths also work). Only configured CV codes need filled variants; do not invent extra CVs.

Full `body` is returned with a separate local PDF link. `short_body` must render to at most 300 characters, without attachment claims or PDF links. `subject` is literal text or null. Allowed body placeholders: greeting, company_phrase, candidate_name, location, years_experience, work_authorization_phrase. Do not use unknown years in a template.

Use `message URL` or `message URL --short`. They never send messages. --mark-sent only records an explicitly authorized local convention, after setup and rendering succeed. --rewrite rephrases an earlier requested draft without another mark. Normal review/history gates remain.
