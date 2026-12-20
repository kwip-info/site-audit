"""Audit a local static site before deployment. Never requests a URL."""
import argparse
import json
from collections import Counter, defaultdict
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlsplit
from xml.etree import ElementTree

from PIL import Image


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.meta = defaultdict(list)
        self.links = []
        self.ids = Counter()
        self.headings = []
        self.problems = []
        self.feed(path.read_text(encoding="utf-8"))
        self.close()

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "").strip() for k, v in attrs}
        if "id" in a:
            self.ids[a["id"]] += 1
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self.headings.append(int(tag[1]))
        if tag == "link" and "canonical" in a.get("rel", "").lower().split():
            self.meta["canonical"].append(a.get("href", ""))
        elif tag == "meta":
            key = a.get("property") or a.get("name")
            if key:
                self.meta[key.lower()].append(a.get("content", ""))
        if tag == "base" and "href" in a:
            self.problems.append("unsupported base URL")
        if tag == "img" and "alt" not in a:
            self.problems.append(f"line {self.getpos()[0]} missing image alt attribute")
        attr = {"a": "href", "img": "src", "script": "src", "link": "href"}.get(tag)
        if attr in a:
            self.links.append((self.getpos()[0], a[attr]))


def route(path, root):
    relative = path.relative_to(root).as_posix()
    return "/" + quote(relative.removesuffix("index.html") if path.name == "index.html" else relative)


def local_file(root, url_path):
    decoded = unquote(url_path).lstrip("/")
    if "\x00" in decoded or "\\" in decoded or ".." in decoded.split("/"):
        return None
    try:
        file = (root / decoded).resolve()
        if not file.is_relative_to(root):
            return None
        if file.is_dir():
            file = (file / "index.html").resolve()
        elif url_path.endswith("/"):
            return None
        return file if file.is_relative_to(root) and file.is_file() else None
    except (OSError, RuntimeError):
        return None


def audit(root, origin, prefix="/"):
    root = Path(root).resolve()
    origin = origin.rstrip("/")
    base = urlsplit(origin)
    _ = base.port  # Reject malformed port numbers.
    if (base.scheme not in ("http", "https") or not base.hostname or base.username is not None
            or base.path or base.query or base.fragment):
        raise ValueError("Expected an HTTP(S) origin without a path")
    if not root.is_dir() or not prefix.startswith("/") or not prefix.endswith("/"):
        raise ValueError("Supply a build directory and a prefix like /posts/")

    errors, pages, cards = [], {}, {}

    def page(path):
        if path not in pages:
            pages[path] = Page(path)
        return pages[path]

    def resolve(address, ref):
        url = urlsplit(urljoin(address, ref))
        if (url.scheme, url.netloc) != (base.scheme, base.netloc):
            return None, url
        return local_file(root, url.path), url

    def inspect_card(path):
        if path not in cards:
            try:
                with Image.open(path) as image:
                    image.load()
                    cards[path] = image.size
            except (OSError, ValueError, Image.DecompressionBombError):
                cards[path] = None
        return cards[path]

    expected = set()
    for path in sorted(root.rglob("*.html")):
        name = route(path, root)
        if not name.startswith(prefix):
            continue
        if local_file(root, name) != path:
            errors.append(f"{name} unsafe or ambiguous path")
            continue
        address = origin + name
        expected.add(address)
        doc = page(path)
        issues = list(doc.problems)
        if doc.headings.count(1) != 1:
            issues.append("expected one h1")
        for prev, curr in zip(doc.headings, doc.headings[1:]):
            if curr > prev + 1:
                issues.append(f"heading jump h{prev} to h{curr}")
        for anchor, count in doc.ids.items():
            if count > 1 or not anchor:
                issues.append(f"duplicate or empty id {anchor!r}")

        def single(key):
            values = doc.meta[key]
            if len(values) != 1 or not values[0]:
                issues.append(f"expected one nonempty {key}")
                return ""
            return values[0]

        for key in ("canonical", "og:url"):
            if single(key) != address:
                issues.append(f"{key} should be {address}")
        for key in ("description", "og:title", "og:description", "og:type", "twitter:card"):
            single(key)
        declared = (single("og:image:width"), single("og:image:height"))
        for key in ("og:image", "twitter:image"):
            single(key + ":alt")
            ref = single(key)
            if not ref.startswith(origin + "/"):
                issues.append(f"{key} needs an absolute same-origin URL")
                continue
            file = local_file(root, urlsplit(ref).path)
            if not file or not (size := inspect_card(file)):
                issues.append(f"missing or unreadable {key}")
            elif key == "og:image" and tuple(map(str, size)) != declared:
                issues.append(f"og:image dimensions should be {size[0]}x{size[1]}")

        for line, ref in doc.links:
            try:
                target, url = resolve(address, ref)
            except ValueError:
                issues.append(f"line {line} malformed URL")
                continue
            if (url.scheme, url.netloc) != (base.scheme, base.netloc):
                continue
            if target is None:
                issues.append(f"line {line} missing target {url.path}")
            elif url.fragment and target.suffix == ".html" and unquote(url.fragment) not in page(target).ids:
                issues.append(f"line {line} missing anchor {url.path}#{url.fragment}")
        errors.extend(f"{name} {issue}" for issue in issues)

    if not expected:
        errors.append("no HTML pages matched")
    sitemap = local_file(root, "/sitemap.xml")
    if not sitemap:
        errors.append("missing sitemap.xml")
    else:
        try:
            tree = ElementTree.parse(sitemap)
            if tree.getroot().tag.split("}")[-1] != "urlset":
                errors.append("expected sitemap urlset")
            listed = Counter()
            for entry in tree.findall("./{*}url"):
                locations = entry.findall("./{*}loc")
                if len(locations) != 1 or not (locations[0].text or "").strip():
                    errors.append("sitemap entry needs exactly one loc")
                    continue
                listed[locations[0].text.strip()] += 1
            for url, count in sorted(listed.items()):
                if not url.startswith(origin + "/"):
                    errors.append(f"sitemap unexpected origin {url}")
                elif url.startswith(origin + prefix):
                    if count > 1:
                        errors.append(f"sitemap duplicate {url}")
                    if url not in expected:
                        errors.append(f"sitemap unexpected URL {url}")
            errors.extend(f"sitemap missing {url}" for url in sorted(expected - listed.keys()))
        except ElementTree.ParseError:
            errors.append("invalid sitemap.xml")
    return {"pages": len(expected), "cards": len(cards), "errors": errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--prefix", default="/", help="Only check a URL subtree, e.g. /work/")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        report = audit(args.root, args.origin, args.prefix)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for issue in report["errors"]:
            print(issue)
        def count(n, label):
            return f"{n} {label}" + ("" if n == 1 else "s")
        print(", ".join((count(report["pages"], "page"), count(report["cards"], "card"),
                         count(len(report["errors"]), "issue"))))
    return int(bool(report["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
