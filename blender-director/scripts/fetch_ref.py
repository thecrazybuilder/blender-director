"""Fetch one selected Commons motion study into a new local reference folder."""
import argparse
import hashlib
from http.client import HTTPException
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from find_refs import AGENT

TYPES = {".webm": ("video/webm",), ".mp4": ("video/mp4",), ".gif": ("image/gif",),
         ".ogg": ("video/ogg", "application/ogg"), ".ogv": ("video/ogg", "application/ogg")}


class _Direct(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("Expected the original file from Wikimedia Commons without redirects")


def fetch(result, dest, *, max_mib=80):
    """Validate a report entry and cache the original, source information and checksum together."""
    if type(max_mib) is not int or not 1 <= max_mib <= 512:
        raise ValueError("Set a download cap between 1 and 512 MiB")
    if (not isinstance(result, dict) or result.get("origin") != "commons" or
            any(not isinstance(result.get(k), str) or not result[k].strip()
                for k in ("source", "title", "license", "media_url", "kind"))):
        raise ValueError("Choose a Commons result with a description page and license")
    title = result["title"].replace(" ", "_")
    page = urlsplit(result["source"])
    if (page.scheme != "https" or page.netloc != "commons.wikimedia.org" or
            unquote(page.path).replace(" ", "_") != "/wiki/File:"+title):
        raise ValueError("Source page must match the selected title")
    url = urlsplit(result["media_url"])
    path = unquote(url.path)
    if (url.scheme != "https" or url.netloc != "upload.wikimedia.org" or
            not re.fullmatch(r"/wikipedia/commons/[a-f0-9]/[a-f0-9]{2}/[^/\\]+", path) or
            Path(path).name != title):
        raise ValueError("Expected the Commons original that matches the selected title")
    suffix = Path(path).suffix.lower()
    if suffix not in TYPES or result["kind"] not in ("video","animation"):
        raise ValueError("Select a supported movie or animated GIF")
    size = result.get("size")
    if type(size) is not int or not 0 < size <= max_mib * 1024**2:
        raise ValueError("Clip size unknown or over the download cap. Choose a smaller study.")
    dest = Path(dest)
    if dest.exists() or dest.is_symlink():
        raise FileExistsError("Use a new reference folder")
    dest.parent.mkdir(parents=True, exist_ok=True)
    request = Request(url._replace(query="", fragment="").geturl(), headers={"User-Agent": AGENT})
    with TemporaryDirectory(dir=dest.parent) as tmp:
        clip = Path(tmp)/("source"+suffix)
        checksum = hashlib.sha256()
        with build_opener(_Direct()).open(request, timeout=25) as response, clip.open("xb") as out:
            if response.headers.get_content_type() not in TYPES[suffix]:
                raise ValueError("Unexpected media type from Commons")
            left = size
            while left:
                block = response.read(min(left, 256*1024))
                if not block:
                    raise ValueError("Incomplete study. Refresh the search.")
                checksum.update(block)
                out.write(block)
                left -= len(block)
            if response.read(1):
                raise ValueError("Source size changed. Refresh the search.")
        receipt = dict(result, file=clip.name, sha256=checksum.hexdigest())
        (clip.parent/"source.json").write_text(json.dumps(receipt, indent=2, allow_nan=False)+"\n")
        dest.mkdir()
        (clip.parent/"source.json").rename(dest/"source.json")
        clip.rename(dest/clip.name)
    return dest/clip.name


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("report", type=Path, help="JSON report from find_refs.py")
    cli.add_argument("--pick", type=int, required=True, help="Result number starting at 1")
    cli.add_argument("--out", type=Path, required=True, help="New local reference folder")
    cli.add_argument("--max-mib", type=int, default=80)
    args = cli.parse_args()
    try:
        rows = json.loads(args.report.read_text())["results"]
        if not 1 <= args.pick <= len(rows):
            raise ValueError("Pick an existing result starting at 1")
        print(fetch(rows[args.pick-1], args.out, max_mib=args.max_mib))
    except (KeyError, OSError, ValueError, TypeError, HTTPException) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
