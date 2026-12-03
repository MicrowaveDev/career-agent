# Message variants

messages.json contains 12 role/CV combinations, each with `body` (full) and `short_body` (at most 300 rendered characters). Roles: hr, developer, founder. CVs: bn, fr, pr, ai.

Candidate details are populated from local config.json: candidate_name, location, years_experience and work_authorization_phrase. The registry supplies greeting and company_phrase. Edit templates for your verified experience and preferences; don't treat example text as evidence of qualifications.

Full drafts include a separate local PDF link and assume an attached CV. Short drafts have no subject, attachment claim or PDF link; only body is shown. Rendering checks length before optional send bookkeeping and can reduce company/greeting personalization without cutting sentences.

Use `message URL` or `message URL --short`. These commands never send messages. --mark-sent is only for an explicitly authorized local convention; --rewrite rephrases a previously requested draft without a second mark. Normal review/history gates remain. Do not publish local candidate configuration, CVs or contact data.
