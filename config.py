"""Every setting of the PC141 assistant, in one place.

The usual edits are:
  - each August: CALENDAR_YEAR, CALENDAR_ENDS and the Academic Calendar links (`y=` in the URL);
  - adding or dropping a Laurier page in LAURIER_PAGES;
  - moving to a local model server: MODELS = "local" and STATE = "local" (see MAINTAINING.md).

Course PDFs are not listed here: every PDF in files/ is used, cited by its file name.
"""
from datetime import date

# Where the models run: "cloudflare" (Workers AI's free allowance) or "local" (models/local.py).
MODELS = "cloudflare"
# Where the indexer keeps its state between builds (labels, the last index, the last build's
# result): "cloudflare" (Workers KV) or "local" (the state/ folder).
STATE = "cloudflare"

# --- Models ---------------------------------------------------------------------------------
CLOUDFLARE_MODELS = {
    "embed": "@cf/baai/bge-small-en-v1.5",  # 384 numbers per text, mean pooling
    "rerank": "@cf/baai/bge-reranker-base",
    "generate": "@cf/google/gemma-4-26b-a4b-it",  # answers and section labels
}
LOCAL_MODELS = {
    "embed": "BAAI/bge-small-en-v1.5",  # fastembed, mean pooling like Workers AI
    "rerank": "BAAI/bge-reranker-base",  # fastembed
    "generate": "gemma4:26b",  # Ollama
    "ollama_url": "http://127.0.0.1:11434",
    # Tokens of prompt + reply Ollama makes room for. Its default (4096) is too small: the longest
    # answer prompts (instructions + 8 sources) are about 5,000 tokens, and Ollama refuses them.
    "context": 16384,
}

# --- Cloudflare -----------------------------------------------------------------------------
# Not secret. The API token is PC141_API_TOKEN in the environment (or `npx wrangler login`).
CLOUDFLARE_ACCOUNT_ID = "33f8b40a94124ce827f385f493ec5276"
KV_NAMESPACE_ID = "bcfd24983dfa49678331e43d15d57df8"  # pc141-state; also in cloudflare/wrangler.jsonc
D1_DATABASE_ID = "e749ca9b-468c-42d9-b426-a1e8f504705c"  # pc141-app; also in cloudflare/wrangler.jsonc
WORKER_URL = "https://wlu-rag-api.nobodyknownothing.workers.dev"
SITE_URL = "https://pc141-assistant.vercel.app"  # the only other website allowed to call the API

# --- Limits ---------------------------------------------------------------------------------
QUESTIONS_PER_IP_PER_DAY = 10  # the count resets at 00:00 UTC, with the Workers AI allowance
REPORTS_PER_IP_PER_DAY = 20  # "This answer is wrong" reports
MAX_QUESTION_CHARS = 500
MAX_REPORT_CHARS = 20_000  # the reported answer, as JSON
# New sections labelled per build. A label costs roughly 10-15 of the 10,000 daily neurons that
# students also use; sections past the cap are searchable at once and labelled by later builds.
MAX_LABELS_PER_BUILD = 120

# --- Reported answers on GitHub -------------------------------------------------------------
# Each "This answer is wrong" report also opens an issue labelled "report" in this repository,
# once the REPORTS_GITHUB_TOKEN secret is set, and only while the repository is private
# (MAINTAINING.md). Reports past the daily cap are kept in the database only.
GITHUB_REPO = "NobodyKnowNothing/pc141-assistant"
REPORT_ISSUES_PER_DAY = 20  # issues opened per UTC day, from all visitors together

# --- Laurier pages --------------------------------------------------------------------------
# Pages are re-fetched once their saved copy is older than the start of the current term, and by
# `python -m indexer --refresh-laurier`.
TERM_STARTS = [(1, 1), (5, 1), (9, 1)]  # (month, day): winter, spring, fall
# The Academic Calendar links below are for one academic year (y=93 is 2026/27). Update them,
# and these two settings, each August; /status warns once CALENDAR_ENDS has passed.
CALENDAR_YEAR = "2026/27"
CALENDAR_ENDS = date(2027, 8, 31)

CALENDAR = f"Undergraduate Academic Calendar {CALENDAR_YEAR}"
POLICIES = "Laurier University Policies"
_cal = "https://academic-calendar.wlu.ca/"
_students = "https://students.wlu.ca/"
_policy = "https://www.wlu.ca/about/governance/assets/resources/"

# Official Laurier pages a PC141 student is likely to need: the Academic Calendar's rules and
# dates, the student pages that explain them, and the university policies on academic integrity,
# accommodation, conduct, safety and student records. Policies take their title from the page.
# An id names the page in citations' links and in /status; keep it when a URL changes.
LAURIER_PAGES = [
    # Academic Calendar (year-specific links: see CALENDAR_YEAR)
    {"id": "exams", "title": "Examinations", "publisher": CALENDAR, "url": _cal + "section.php?cal=1&s=1174&sp=3905&ss=4668&y=93"},
    {"id": "grades", "title": "Grades", "publisher": CALENDAR, "url": _cal + "section.php?cal=1&s=1174&sp=3904&ss=4668&y=93"},
    {"id": "add-drop", "title": "Adding and Dropping Courses", "publisher": CALENDAR, "url": _cal + "section.php?cal=1&s=1174&sp=3893&ss=4667&y=93"},
    {"id": "petitions", "title": "Faculty Petitions", "publisher": CALENDAR, "url": _cal + "section.php?cal=1&s=1174&sp=3910&ss=4669&y=93"},
    {"id": "student-regulations", "title": "Student Regulations", "publisher": CALENDAR, "url": _cal + "section.php?cal=1&s=1174&sp=3919&ss=4671&y=93"},
    {"id": "dates-fall", "title": "Academic & Related Dates: Fall Term 2026 (12-week courses)", "publisher": CALENDAR, "url": _cal + "dates.php?cal=1&t=462&y=93"},
    {"id": "dates-winter", "title": "Academic & Related Dates: Winter Term 2027 (12-week courses)", "publisher": CALENDAR, "url": _cal + "dates.php?cal=1&t=463&y=93"},
    # Student pages
    {"id": "misconduct-defined", "title": "Academic Misconduct Defined", "publisher": "Laurier Students: Academic Integrity", "url": _students + "academics/support-and-advising/academic-integrity/types-of-academic-misconduct.html"},
    {"id": "misconduct-procedures", "title": "Academic Misconduct Procedures", "publisher": "Laurier Students: Academic Integrity", "url": _students + "academics/support-and-advising/academic-integrity/academic-misconduct-procedures.html"},
    {"id": "gen-ai", "title": "Gen AI Student Resource Hub", "publisher": "Laurier Students: Academic Integrity", "url": _students + "academics/support-and-advising/academic-integrity/gen-ai-student-resource-hub.html"},
    {"id": "deferred-exams", "title": "Deferred Exams", "publisher": "Laurier Students: Exams", "url": _students + "academics/exams/deferred-exams.html"},
    {"id": "disruptions", "title": "Managing Unexpected Academic Disruptions", "publisher": "Laurier Students: Dean of Students", "url": _students + "support-and-wellness/student-affairs/dean-of-students/assets/resources/managing-unexpected-academic-disruptions.html"},
    {"id": "petitions-appeals", "title": "Academic Petitions and Appeals", "publisher": "Laurier Students: Calendars and Petitions", "url": _students + "academics/support-and-advising/calendars-and-petitions/petitions-and-appeals/index.html"},
    {"id": "accessible-learning", "title": "Accessible Learning", "publisher": "Laurier Students: Accessible Learning", "url": _students + "academics/support-and-advising/accessible-learning/index.html"},
    # University policies and their procedures
    {"id": "policy-12-2", "title": "Policy 12.2 Student Code of Conduct: Academic Misconduct", "publisher": POLICIES, "url": _policy + "12.2-student-code-of-conduct.html"},
    {"id": "procedures-12-2", "publisher": POLICIES, "url": _policy + "procedures-for-student-code-of-conduct.html"},
    {"id": "policy-2-3", "title": "Policy 2.3 Academic Accommodation of Students with Disabilities", "publisher": POLICIES, "url": _policy + "2.3-academic-accommodation-of-students-with-disabilities.html"},
    {"id": "procedures-2-3", "publisher": POLICIES, "url": _policy + "procedures-for-undergraduate-and-graduate-student-accommodations-2.3.html"},
    {"id": "policy-2-5", "publisher": POLICIES, "url": _policy + "2.5-policy-on-academic-disruption.html"},
    {"id": "policy-6-1", "publisher": POLICIES, "url": _policy + "6.1-prevention-of-harassment-and-discrimination.html"},
    {"id": "procedures-6-1", "publisher": POLICIES, "url": _policy + "procedures-relating-to-the-prevention-of-harassment-and-discrimination-policy-6.1.html"},
    {"id": "policy-7-6", "publisher": POLICIES, "url": _policy + "7.6-severe-weather-storm-closing.html"},
    {"id": "procedures-7-6", "publisher": POLICIES, "url": _policy + "procedures-relating-to-policy-on-university-closing-due-to-severe-weather-7.6.html"},
    {"id": "policy-7-16", "publisher": POLICIES, "url": _policy + "7.16-laboratory-health-and-safety.html"},
    {"id": "policy-9-3", "publisher": POLICIES, "url": _policy + "9.3-classroom-use-of-electronic-devices.html"},
    {"id": "policy-9-6", "publisher": POLICIES, "url": _policy + "9.6-use-procurement-and-developmnt-of-generative-artificial-intelligence.html"},
    {"id": "policy-10-2", "publisher": POLICIES, "url": _policy + "10.2-student-records.html"},
    {"id": "policy-10-2-appendix-a", "publisher": POLICIES, "url": _policy + "10.2-appendix-a-documents-included-in-the-student-academic-record-and-official-academic-transcript.html"},
    {"id": "policy-12-3", "publisher": POLICIES, "url": _policy + "12.3-non-academic-student-code-of-conduct.html"},
    {"id": "procedures-12-3", "publisher": POLICIES, "url": _policy + "procedures-for-non-academic-student-code-of-conduct.html"},
    {"id": "policy-12-4", "publisher": POLICIES, "url": _policy + "12.4-gendered-and-sexual-violence-policy.html"},
    {"id": "procedures-12-4", "publisher": POLICIES, "url": _policy + "procedures-relating-to-gendered-and-sexual-violence-policy-12.4.html"},
    {"id": "policy-12-5", "publisher": POLICIES, "url": _policy + "12.5-student-mental-health-policy.html"},
    {"id": "procedures-12-5", "publisher": POLICIES, "url": _policy + "procedures-for-student-mental-health-policy-12.5.html"},
]


def authority(url):
    """How much weight a page carries: policies and the Calendar are the rules, other pages explain them."""
    if url.startswith("https://www.wlu.ca/about/governance/"):
        return "policy"
    if url.startswith("https://academic-calendar.wlu.ca/"):
        return "calendar"
    return "guidance"


def term_start(today):
    """The first day of the term `today` is in."""
    return max(date(today.year, m, d) for m, d in TERM_STARTS if date(today.year, m, d) <= today)
