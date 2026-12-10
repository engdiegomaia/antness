# Publishing documentation on GitHub

The repository contains two documentation formats:

- GitHub Pages renders `docs/` into a navigable user/reference site.
- `wiki/` contains Markdown pages ready to import into the separate GitHub Wiki
  repository when the Wiki feature is enabled.

## GitHub Pages

The workflow `.github/workflows/docs-pages.yml` builds on pushes to `main`. To activate
deployment, open repository **Settings → Pages**, select **GitHub Actions** as the build
and deployment source, then merge the documentation change to `main`. The expected project
site URL is `https://engdiegomaia.github.io/antness/`; the first deployment is not claimed
until the workflow completes successfully.

The build uses GitHub's Jekyll Pages action. Action references are pinned to verified
commit SHAs. Pull requests do not deploy. Page publication is a GitHub-side effect of a
merge to the configured default branch and the successful Pages workflow.

## GitHub Wiki

GitHub stores a repository Wiki in a separate Git repository. If the Wiki tab is absent,
enable **Settings → General → Features → Wikis** first. The `.wiki.git` remote does not
exist until GitHub has enabled/initialized the repository Wiki.

After enabling it, import the page files using Git directly:

```bash
git clone https://github.com/engdiegomaia/antness.wiki.git /tmp/antness-wiki
cp wiki/*.md /tmp/antness-wiki/
cd /tmp/antness-wiki
git add Home.md User-Guide.md Qualification-Plan.md Report-Results.md \
  Safety-and-Evidence.md Release-Policy.md
git commit -m "docs(wiki): publish Antness user and qualification guides"
git push origin HEAD
```

For an existing Wiki, inspect its current branch and changes before copying. Resolve any
conflict and never force-push over Wiki content. The Wiki import and Pages deployment are
separate publication actions.

## Source ownership

`docs/` and the task manifests are the repository sources of truth. The Wiki is a reader
copy. When changing a guide, update its source in this repository first, then sync the
corresponding Wiki page. Do not record user qualification results in a published page
until they have been reported and reviewed; the machine-readable task log remains the
progress record.
