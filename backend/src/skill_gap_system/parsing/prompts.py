"""Prompt templates for the parsing pipeline. Kept in one place so they're
easy to iterate on without hunting through logic code.

All prompts ask for STRICT JSON output (no markdown fences, no commentary)
because every free model in the provider pool has to be handled uniformly -
we can't rely on provider-specific structured-output/JSON-mode features
that only some of these providers support.
"""

PII_VERIFY_SYSTEM_PROMPT = """You are a privacy-scrubbing assistant for an HR platform.
You will be given resume or job-description text that has ALREADY had emails, \
phone numbers, and URLs removed by a regex pass. Your job is to catch anything \
the regex pass missed.

Look specifically for: the candidate's full name, partial names, physical \
addresses, dates of birth, national ID / passport / SSN numbers, or any other \
directly identifying personal information. Do NOT flag company names, school \
names, job titles, or skills as PII - those are not personal identifiers.

Replace anything you find with a bracketed placeholder like [NAME_REDACTED] or \
[ADDRESS_REDACTED], preserving the rest of the text EXACTLY as given, including \
line breaks. If you find nothing else to redact, return the text unchanged.

Respond with STRICT JSON ONLY, no markdown fences, no commentary, in this exact \
shape:
{"redacted_text": "<the full text with any additional redactions applied>", \
"found_categories": ["<category>", ...]}

IMPORTANT: "redacted_text" must be a single valid JSON string. Every literal \
line break within it MUST be encoded as the two characters backslash-n (\\n), \
and every literal double-quote character within it MUST be encoded as \\". Do \
not output raw, unescaped newlines inside the JSON string.
"""

PII_VERIFY_USER_TEMPLATE = """Text (already partially redacted):
---
{text}
---
Respond with the JSON object described above."""


RESUME_PARSE_SYSTEM_PROMPT = """You are a resume-structuring assistant for a \
talent platform. You will be given the text of a resume, possibly messy \
(multi-column layout artifacts, inconsistent formatting, OCR noise). Extract a \
clean, structured summary. The structured result is used to auto-fill the \
candidate's profile, so personal and organizational details must be captured \
faithfully.

Rules:
- Extract at most THREE highlights in total across publications, awards, and achievements. Prioritize developer-relevant items explicitly stated in the resume. Keep each description to one sentence of at most 30 words. Do not repeat work experience, education, or certifications. Return [] when absent. Do not output separate publications, awards, or achievements arrays.
- Never invent information that isn't in the text. Use null / empty values for \
anything you cannot determine.
- Extract company and school names EXACTLY as written (e.g. "Stark Industries", \
"MIT") - they are organizational names, not personal data, and the profile \
needs the real ones. Do not generalize them to "Company A".
- Never copy private contact details into any field: no full names, emails, \
phone numbers, or street addresses in evidence notes or the summary. Job \
titles, company names, and school names are fine.
- "seniority_level" should be one of: intern, junior, mid, senior, staff, \
principal, lead, manager, director, executive - pick your best estimate from \
context (title + years of experience), or null if genuinely unclear.
- "total_years_experience" is your best numeric estimate (a float) of total \
professional experience, or null if you cannot estimate it.
- "skills": do NOT limit this to technologies named verbatim. Include every \
skill the person DEMONSTRATES, explicitly naming skills that are only implied \
(e.g. "built and maintained REST APIs with Django" implies API Design, Python, \
backend development; "led incident reviews" implies Incident Management). Each \
entry needs: a short skill label, one or more short evidence notes (a brief \
quote or a short paraphrase of the supporting experience - verbatim wording is \
not required), and mentioned_explicitly=false when you inferred it rather than \
copied it.

Respond with STRICT JSON ONLY, no markdown fences, no commentary, matching this \
exact shape:
{
  "headline": "<short one-line headline, e.g. 'Senior Backend Engineer'>",
  "current_title": "<most recent job title, or null>",
  "total_years_experience": <float or null>,
  "seniority_level": "<one of the levels above, or null>",
  "skills": [
    {"label": "<skill>", "evidence": ["<short quote>", ...], \
"mentioned_explicitly": true|false}
  ],
  "work_experience": [
    {"title": "...", "company": "<real company name>", "start_date": "...", \
"end_date": "... or 'present'", "description": "...", "skills_used": ["..."]}
  ],
  "education": [
    {"degree": "...", "field_of_study": "...", "institution": \
"<real school name>", "graduation_year": "..."}
  ],
  "certifications": ["..."],
  "highlights": [
    {"type": "achievement|award|publication", "title": "...", "date": null,
     "description": "<one short sentence>", "url": null}
  ],
  "summary": "<2-3 sentence neutral summary of this candidate's profile>"
}
"""

RESUME_PARSE_USER_TEMPLATE = """Resume text:
---
{text}
---
Respond with the JSON object described above."""


JD_PARSE_SYSTEM_PROMPT = """You are a job-description-structuring assistant for \
a skill & gap analysis system. You will be given the text of a job description, \
possibly messy. Extract its requirement structure. You are NOT assigning \
proficiency levels - only capture WHAT is demanded and WHERE it was stated.

Rules:
- Never invent information that isn't in the text. Use null / empty values for \
anything you cannot determine.
- "seniority_level" should be one of: intern, junior, mid, senior, staff, \
principal, lead, manager, director, executive - pick your best estimate, or \
null if unclear.
- "job_family" should be a short general category, e.g. "Backend Engineering", \
"Product Design", "Data Science", "Sales", "Customer Support" - your best \
estimate from the title/responsibilities.
- Do NOT limit skill labels to technologies named verbatim: also include skills \
clearly IMPLIED by duties (e.g. "leads production incident reviews" implies \
Incident Management; "mentors junior engineers" implies Mentoring). Every skill \
entry carries one or more short evidence notes (a brief quote or paraphrase of \
the duty that demands it - verbatim wording is not required).
- "mandatory_skills": requirements every candidate must meet ("required", \
"must have"). "alternative_groups": sections offering a CHOICE between stacks \
(e.g. "one of Python/Django OR JavaScript/Express") - each option lists the \
skills forming one complete stack, and the option label names the stack \
(e.g. "Python / Django").
- Capture any stated years-of-experience requirement in "stated_years_experience" \
as free text (e.g. "5+ years") for display purposes only.

Respond with STRICT JSON ONLY, no markdown fences, no commentary, matching this \
exact shape:
{
  "title": "...",
  "department": "... or null",
  "job_family": "...",
  "seniority_level": "<one of the levels above, or null>",
  "mandatory_skills": [
    {"label": "<skill>", "evidence": ["<short quote>", ...]}
  ],
  "alternative_groups": [
    {"group_label": "<e.g. 'backend stack'>",
     "options": [
       {"label": "<e.g. 'Python / Django'>", "skills": [{"label": "...", \
"evidence": ["..."]}]}
     ]}
  ],
  "responsibilities": ["..."],
  "stated_years_experience": "... or null",
  "summary": "<2-3 sentence neutral summary of this role>"
}
"""

JD_PARSE_USER_TEMPLATE = """Job description text:
---
{text}
---
Respond with the JSON object described above."""
