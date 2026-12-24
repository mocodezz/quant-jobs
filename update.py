"""Refresh site/jobs.json from each firm's public job feed. Standard library only.

A job closes after it is missing from two successful checks of its firm in a row.
A failed check changes nothing for that firm.
"""
import json
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).parent
MISSES_TO_CLOSE = 2

URLS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs",
    "lever": "https://api.lever.co/v0/postings/{}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{}",
}

# Some Jane Street titles use Lisu letters that look like Latin capitals.
LOOKALIKES = str.maketrans("ꓐꓑꓓꓔꓖꓗꓙꓚꓜꓝꓞꓟꓠꓡꓢꓣꓥꓦꓧꓨꓪꓫꓬꓮꓰꓲꓳꓴ",
                           "BPDTGKJCZFFMNLSRVVHGWXYAEIOU")

# First match wins, so the order matters.
AREAS = [
    ("Engineering", r"software (engineer|developer)|quant\w* develop(er|ment)"),
    ("Other", r"recruit|sourc(er|ing)|counsel|legal|compliance|accountant|accounting|human resources|\btax\b"
     r"|surveillance|business development|administrative|editor|middle office|trad(e|ing) (operations|support)"
     r"|opérations"),
    ("Engineering", r"software|developer(?! \(quant)|engineer|devops|programmer|fpga|architect"),
    ("Quant research", r"quant\w* (research|strateg|analyst|risk|finance)|quants?\b(?=\W*\d*$)|\bquant\b|research(er)?\b.*(quant|systematic|alpha)"
     r"|(alpha|algo\w*|performance|crypto|statarb|mft|hft) research|strategist.*systematic|member of research staff"
     r"|algo\w* develop|algo developer"),
    ("Data and machine learning", r"machine learning|deep learning|data scien|\bllms?\b|\bai\b|\bml\b|reinforcement"),
    ("Trading", r"trader|trading|execution"),
    ("Quant research", r"^(senior |lead |campus )?researcher|research intern"),
]
EVENTS = "Events and sign-ups"
LEVELS = [
    ("Experienced", r"recruit|sourc(er|ing)|talent acquisition|instructor|teaching|campus talent associate|experienced professionals"),
    (EVENTS, r"talent (pool|community|network)|emerging talent|expressions? of interest|interest form|sneak peek"
     r"|networking|chess academy|^discover |kickstarter|\w+focus:|coffee chat|\bevent\b|connect with us|\bconnect 20|\bpact 20|early engagement"
     r"|general application|competition|open day|insight (day|week|program)|spring week"),
    ("Internship", r"\bintern(ship)?s?\b|stagiaire|\bco-?op\b|off-cycle|placement|working student"
     r"|summer (analyst|associate)"),
    ("Graduate", r"\bgrad(uate)?s?\b|campus|entry[- ]level|early careers?|\bph\.?ds?\b|academy|launchpad"
     r"|\bfellow(ship)?\b|bachelor|\b20[23]\d\b"),
]


# Greenhouse fields that firms use to say who a role is for.
TAG_FIELDS = {
    "Candidate Type (for job posting)", "Careers Site Section", "Employment Type", "Experience",
    "Experience (for job posting)", "Job Board Experience Level", "Job Classification", "Job Type",
    "Website Job Category Filter", "Website Level Mapping", "Website filters", "Worker Sub Type",
    "Workforce Sub-Type",
}
TAG_LEVELS = [
    (EVENTS, r"early engagement"),
    ("Internship", r"\bintern(ship)?s?\b|working student"),
    ("Graduate", r"\bgrad(uate)?s?\b|campus|student|early careers?"),
]


def first_match(rules, title, default):
    return next((name for name, pattern in rules if re.search(pattern, title, re.I)), default)


def area_of(title):
    return first_match(AREAS, title, "Other")


def level_of(title, tags=""):
    """Role type from the title, then from the firm's own labels (many titles don't say)."""
    level = first_match(LEVELS, title, None)
    if level in ("Experienced", EVENTS, "Internship"):
        return level
    return first_match(TAG_LEVELS, tags, level or "Experienced")


def greenhouse_tags(job):
    return "; ".join(str(m["value"]) for m in job.get("metadata") or []
                     if m["name"] in TAG_FIELDS and m.get("value"))


def utc(value):
    """ISO text or epoch milliseconds to a UTC timestamp, or None."""
    if not value:
        return None
    if isinstance(value, (int, float)):
        moment = datetime.fromtimestamp(value / 1000, timezone.utc)
    else:
        moment = datetime.fromisoformat(value).astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(source, data):
    """Turn one firm's feed into a list of jobs. Raises if the shape is wrong."""
    system = source["system"]
    if system == "greenhouse":
        rows = [(j["id"], j["title"], (j.get("location") or {}).get("name"), j["absolute_url"],
                 j.get("first_published"), j.get("application_deadline"), greenhouse_tags(j)) for j in data["jobs"]]
        if len(rows) != data["meta"]["total"]:
            raise ValueError("feed is incomplete")
    elif system == "lever":
        if not isinstance(data, list):
            raise ValueError("unexpected Lever response")
        rows = [(j["id"], j["text"], " / ".join((j.get("categories") or {}).get("allLocations")
                 or [(j.get("categories") or {}).get("location") or ""]), j["hostedUrl"],
                 j.get("createdAt"), None,
                 (j.get("categories") or {}).get("commitment") or "") for j in data]
    else:
        rows = [(j["id"], j["title"], " / ".join([j.get("location") or ""]
                 + [s["location"] for s in j.get("secondaryLocations") or []]), j["jobUrl"],
                 j.get("publishedAt"), None, j.get("employmentType") or "") for j in data["jobs"] if j.get("isListed", True)]
    jobs = []
    for job_id, title, location, url, posted, deadline, tags in rows:
        if not url.startswith("https://"):
            raise ValueError("job link is not https")
        title = " ".join(title.translate(LOOKALIKES).split())
        jobs.append({
            "id": f"{system}:{source['board']}:{job_id}", "firm": source["firm"], "title": title,
            "location": " ".join((location or "").split()), "url": url,
            "area": area_of(title), "level": level_of(title, tags),
            "posted": utc(posted), "deadline": utc(deadline),
        })
    return jobs


def fetch(source, attempts=3):
    url = URLS[source["system"]].format(source["board"])
    request = urllib.request.Request(url, headers={"User-Agent": "quant-jobs-tracker"})
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return parse(source, json.load(response))
        except Exception:
            if attempt == attempts - 1:
                raise
            time.sleep(2 ** attempt)


def merge(saved, firm, found, now):
    """Update `saved` (id -> job) in place with one firm's successful check."""
    current = {job["id"]: job for job in found}
    for job_id, job in current.items():
        old = saved.get(job_id, {})
        saved[job_id] = {**job, "first_seen": old.get("first_seen", now),
                         "missing_since": None, "misses": 0, "closed": None}
    for job_id, job in saved.items():
        if job["firm"] == firm and job_id not in current and not job["closed"]:
            job["misses"] += 1
            job["missing_since"] = job["missing_since"] or now
            if job["misses"] >= MISSES_TO_CLOSE:
                job["closed"] = job["missing_since"]


def run(sources, saved, status, now, fetcher=fetch):
    def check(source):
        try:
            return fetcher(source), None
        except Exception as error:
            return None, f"{type(error).__name__}: {error}"

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(check, sources))
    firms = {}
    for source, (found, error) in zip(sources, results):
        firm = source["firm"]
        before = status.get("firms", {}).get(firm, {})
        open_before = sum(j["firm"] == firm and not j["closed"] for j in saved.values())
        # An empty feed from a firm with several open jobs is more likely a fault than a hiring stop.
        if error is None and not found and open_before >= 5:
            error = "feed was empty"
        if error is None:
            merge(saved, firm, found, now)
        firms[firm] = {"ok": error is None, "error": error,
                       "checked": now if error is None else before.get("checked")}
    return {"updated": now, "firms": firms}


def load(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def main():
    jobs_path, status_path = ROOT / "site/jobs.json", ROOT / "site/status.json"
    saved = {job["id"]: job for job in load(jobs_path, [])}
    now = utc(datetime.now(timezone.utc).isoformat())
    status = run(load(ROOT / "sources.json", []), saved, load(status_path, {}), now)
    lines = [json.dumps(saved[key], ensure_ascii=False) for key in sorted(saved)]
    jobs_path.write_text("[\n" + ",\n".join(lines) + "\n]\n", encoding="utf-8")
    status_path.write_text(json.dumps(status, indent=1) + "\n", encoding="utf-8")
    failed = {firm: s["error"] for firm, s in status["firms"].items() if not s["ok"]}
    still_open = sum(not job["closed"] for job in saved.values())
    print(f"{still_open} open, {len(saved) - still_open} closed, {len(failed)} feeds failed")
    for firm, error in failed.items():
        print(f"  {firm}: {error}")
    return 1 if len(failed) == len(status["firms"]) else 0


if __name__ == "__main__":
    sys.exit(main())
