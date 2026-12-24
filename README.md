# Quant jobs tracker
**Live site:** https://mocodezz.github.io/quant-jobs/
Open roles at 44 quant firms, read hourly from the firms' public Greenhouse, Lever and Ashby feeds.

- `sources.json`: the firms. To add one, add its hiring system and board name.
- `update.py`: reads the feeds and updates `site/jobs.json`. Python 3.11+, no packages needed.
- `site/`: the website. `.github/workflows/update.yml` refreshes and publishes it.

## How a job closes
A job closes when two successful checks of its firm in a row no longer list it. The closing time is the first miss.
A failed check changes nothing. "Closed" means the posting was removed, not that the role was filled.

## Run it
    python3 update.py
    python3 tests/test_update.py
    python3 -m http.server -d site

## Publish it
Push to a public GitHub repository on the `main` branch, then set Settings > Pages > Source to "GitHub Actions".

## Limits
- Area and role type (internship, graduate, event) come from the firm's own labels where it gives them, otherwise from job titles, using the rules in `update.py`, so some are wrong.
- Lever gives the date a posting was created, which can be years before it was last edited.
- Descriptions are not copied. Every role links to the firm's own page.
