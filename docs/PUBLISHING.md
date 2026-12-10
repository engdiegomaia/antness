# Publishing documentation on GitHub

The repository contains two documentation formats:

- GitHub Pages renders `docs/` into a navigable user/reference site.
- `wiki/` contains Markdown pages ready to import into the separate GitHub Wiki
  repository when the Wiki feature is enabled.

## GitHub Pages

The workflow `.github/workflows/docs-pages.yml` builds on pull requests and deploys on
pushes to `main`. The site is configured to use `https://antness.engdiegomaia.com.br/` as its
canonical URL, with no project-site path prefix.

To activate the custom domain:

1. In the repository, open **Settings → Pages** and select **GitHub Actions** as the
   build and deployment source.
2. Under **Custom domain**, enter `antness.engdiegomaia.com.br` and save it. GitHub requires this
   repository setting even though the site is published by Actions.
3. At the DNS provider for `engdiegomaia.com.br`, create this DNS record:

   | Type | Name | Value |
   |------|------|-------|
   | CNAME | `antness` | `engdiegomaia.github.io` |

   Remove conflicting DNS records for `antness` if any exist. The CNAME target is the
   repository owner's GitHub Pages hostname; do not point it at the repository URL or
   include `/antness`.
4. Push or merge the documentation change to `main` and confirm that the **Build Antness
   documentation** workflow completes successfully.
5. In **Settings → Pages**, wait for the custom domain's DNS check to pass, then enable
   **Enforce HTTPS** when GitHub makes it available.

GitHub recommends verifying ownership of a custom domain in the account or organization
settings before adding it to a Pages site. DNS propagation and certificate issuance can
take time. The initial deployment and HTTPS availability should only be considered
complete after the workflow succeeds and the Pages settings show the domain as configured.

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
