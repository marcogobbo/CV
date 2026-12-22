# Curriculum Vitae

`cv.tex` is written by hand, except for the blocks between `% BEGIN AUTO` and `% END AUTO`
(Metrics, Awards, Publications, Presentations). `scripts/update_cv.py` fills those in.

- **Scopus** provides the metrics and journal papers. Crossref and arXiv add author counts and arXiv links.
- **`data/`** holds the rest:
  - `presentations.json`, `awards.json`: edited from the web page in `docs/`.
  - `preprints.json`: kept by hand. An entry disappears from the CV once a published paper has its arXiv ID.
  - `overrides.json`: LaTeX wording that wins over Scopus, by lower-case DOI.
  - `scopus.json`: the last good Scopus result, used when Scopus cannot be reached.
- **GitHub Actions** updates `cv.tex` and `cv.pdf` in every pull request to `main`. On the 1st of each month
  it opens a pull request if the Scopus data changed. It can also be started by hand from the Actions tab.

Run it locally with `python3 scripts/update_cv.py --offline && latexmk -pdf cv.tex`.

## Setup

1. Get a free key at https://dev.elsevier.com and save it as the repository secret `SCOPUS_API_KEY`
   (Settings > Secrets and variables > Actions). If Elsevier gives you an institutional token, save it as `SCOPUS_INSTTOKEN`.
2. Settings > Actions > General: allow GitHub Actions to create pull requests.
3. Make the repository public, then Settings > Pages: deploy from branch `main`, folder `/docs`.
4. Create a fine-grained token for this repository only, with read and write access to Contents and Pull requests.
5. Open https://marcogobbo.github.io/CV/, choose "Set or change the password", and enter the token and a password.
   Repeat steps 4 and 5 when the token expires.

The page is public, but it can only save with the password. The token is stored encrypted in `docs/access.json`,
which anyone can download, so use a long password that you use nowhere else.
