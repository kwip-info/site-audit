[![KWIP · Site Audit · Static site validation](example/site-audit.png)](https://kwip.info/work/site-audit/)

# Site Audit

**Your page says the preview is 1200 × 630. Is the image actually that size?**

Site Audit checks the files in a static website build before deployment. It follows local links and fragments, reads social preview images, and compares canonical URLs with a sitemap. It runs offline, which lets you test an unpublished website against its intended public domain.

[Checking static sites for broken links and missing previews](https://kwip.info/work/site-audit/) · [Where this started](https://kwip.info/work/kwip-journal/) · [Trevor Ewert on LinkedIn](https://www.linkedin.com/in/trevor-ewert/) · [MIT](LICENSE)

## Try the bundled site

Use Python 3.10 or newer. Pillow reads image dimensions. The example uses a fictional domain and requires no web server.

```sh
git clone https://github.com/kwip-info/site-audit.git
cd site-audit
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python site_audit.py example --origin https://example.org
python -m unittest -v
```

Expect `1 page, 1 card, 0 issues`. Change the declared width in [example/index.html](example/index.html) from 1200 to 120 and rerun the command with `--json`.

```json
{
  "pages": 1,
  "cards": 1,
  "errors": [
    "/ og:image dimensions should be 1200x630"
  ]
}
```

Restore the width before running the tests again. The tests make temporary copies of the bundled example and introduce broken anchors, bad metadata, invalid images, sitemap errors and other regressions.

## Run on a build directory

Pass the directory containing the site's root `index.html` and `sitemap.xml`. Use the public origin without a path. The tool maps `notes/index.html` to `/notes/` and `about.html` to `/about.html`.

```sh
python site_audit.py ./dist --origin https://example.org --prefix /notes/ --json
```

The prefix selects the HTML pages and sitemap routes to compare. Links can still point anywhere inside the build. This is useful for checking a portfolio inside a larger site with different conventions for product pages. Running with `--prefix /work/` checked 38 project pages and 38 unique social image files on the KWIP build at release.

| Exit | Meaning |
| --- | --- |
| 0 | All selected checks passed |
| 1 | At least one issue, including an empty selection |
| 2 | Invalid arguments, configuration or input read failure |

Use the command as a build step after generating HTML and before publishing. JSON output gives page and distinct card file counts plus a list of issues. A missing file produces an issue without increasing the card count.

## What the checks assume

- **Links.** Validate local anchor, script, image and link element destinations, including percent-encoded HTML fragments. Ignore external destinations. An HTML base URL is flagged because resolution assumes the page URL.
- **Structure.** Each page has one H1, no skipped levels between consecutive headings and unique, nonempty IDs. Images require an alt attribute. An empty value is allowed for decoration.
- **Sharing.** Require one canonical and Open Graph URL matching the page, a description, Open Graph type, title and description, and a Twitter card type. Both social image URLs must be absolute and same-origin with nonempty alt text. Decode each distinct file once and compare the Open Graph dimensions with the file. Query strings can carry cache versions.
- **Sitemap.** Expect a single XML urlset. Report absent, duplicate and unexpected routes. Exclude redirects, private drafts and error pages from the subtree you select.

Use this on trusted, UTF-8 static builds. The checker does not execute JavaScript, emulate hosting rewrites, inspect CSS URLs, evaluate alt text quality or check the availability of external services. Hosts with different URL policies may need a change to [route](site_audit.py). Keep live browser checks for interactions and rendered layouts.

Copyright © 2026 KWIP LLC. Released under the [MIT license](LICENSE).
