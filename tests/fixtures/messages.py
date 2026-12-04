"""Synthetic outreach content; never read a developer's personal drafts."""


def message_templates():
    return {
        role: {
            code: {
                "subject": "Synthetic %s/%s" % (role, code),
                "body": (
                    "{greeting}\n\nSynthetic %s/%s outreach{company_phrase}. "
                    "I'm {candidate_name}, based in {location}. "
                    "Open to remote roles and hybrid in {location}. I've attached my CV."
                )
                % (role, code),
                "short_body": (
                    "{greeting} Synthetic %s/%s outreach{company_phrase}. "
                    "Open to remote roles and hybrid in {location}. Let's connect."
                )
                % (role, code),
            }
            for code in ("bn", "fr", "pr", "ai")
        }
        for role in ("hr", "developer", "founder")
    }
