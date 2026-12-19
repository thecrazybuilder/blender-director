"""Find motion references in selected folders, YouTube or Wikimedia Commons."""
import argparse
from html import unescape
from http.client import HTTPException
import json
import math
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


API = "https://commons.wikimedia.org/w/api.php"
AGENT = "BlenderDirector/1.0 (https://github.com/thecrazybuilder/blender-director)"
KINDS = {ext: kind for kind, extensions in {
    "video": "mp4 m4v mov mkv webm ogv mpg mpeg avi",
    "animation": "gif apng fbx glb gltf abc usd usda usdc usdz blend",
    "mocap": "bvh c3d trc amc",
    "still": "jpg jpeg png tif tiff webp avif",
}.items() for ext in extensions.split()}
MAX_ENTRIES = 20_000
MAX_BYTES = 2_000_000


def _terms(text):
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)
    return set(re.findall(r"[^\W_]+", text.casefold()))


def _local(root, warnings):
    path = Path(root).expanduser()
    folder = path.resolve(strict=True)
    if (path.is_symlink() or not folder.is_dir() or folder == Path(folder.anchor)
            or Path.home().is_relative_to(folder)
            or any(p.startswith(".") for p in folder.parts)
            or folder.as_posix() in {"/tmp", "/private", "/private/tmp", "/private/var",
                                    "/Users", "/home", "/opt", "/Applications", "/Library", "/Volumes"}
            or folder.is_relative_to("/private/etc")
            or folder.parts[1] in {"System", "usr", "etc", "bin", "dev", "proc", "sys"}):
        raise ValueError("Choose a specific, visible reference directory")
    pending = [folder]
    count = 0
    while pending:
        parent = pending.pop()
        try:
            with os.scandir(parent) as items:
                for item in items:
                    count += 1
                    if count > MAX_ENTRIES:
                        warnings.append(f"Stopped after {MAX_ENTRIES} entries in {folder}. Narrow the folder.")
                        return
                    if item.name.startswith(".") or item.is_symlink():
                        continue
                    file = Path(item.path)
                    if item.is_dir(follow_symlinks=False):
                        if item.name not in {"node_modules", "__pycache__", "venv", "cache"}:
                            pending.append(file)
                        continue
                    kind = KINDS.get(file.suffix.lower()[1:])
                    if kind and item.is_file(follow_symlinks=False):
                        yield str(file.relative_to(folder).with_suffix("")), dict(
                            title=item.name, source=str(file), kind=kind, origin="local",
                            media_url=None, size=item.stat(follow_symlinks=False).st_size,
                            mime=None, duration=None, creator=None, license=None, license_url=None)
        except OSError as exc:
            warnings.append(f"Could not finish scanning {parent} ({exc.strerror})")


def _url(value, host=None):
    if isinstance(value, str):
        parsed = urlsplit(value)
        if parsed.scheme in (("https",) if host else ("http", "https")) and parsed.netloc:
            if not host or parsed.netloc == host:
                return value
    return None


class CommonsError(Exception):
    pass


def _fetch(request):
    """One bounded retry for transient failures. Don't retry rejected queries or rate limits."""
    for attempt in range(2):
        delay = 1
        try:
            with urlopen(request, timeout=10) as response:
                data = response.read(MAX_BYTES+1)
            if len(data) > MAX_BYTES:
                raise CommonsError("response too large, reduce --limit")
            payload = json.loads(data)
            if not isinstance(payload, dict):
                raise CommonsError("unexpected response")
            if "error" not in payload:
                return payload
            code = str(payload["error"].get("code", "unknown"))
            reason = code if re.fullmatch("[A-Za-z0-9_.-]{1,60}", code) else "API error"
            if reason not in ("maxlag", "cirrussearch-too-busy-error"):
                raise CommonsError(reason)
            delay = 5
        except HTTPError as exc:
            exc.close()
            reason = f"HTTP {exc.code}"
            if not 500 <= exc.code < 600:
                raise CommonsError(reason) from exc
            after = (exc.headers or {}).get("Retry-After", "1")
            if not after.isdecimal() or int(after) > 5:
                raise CommonsError(reason + ", retry later") from exc
            delay = max(1, int(after))
        except (OSError, HTTPException, json.JSONDecodeError, UnicodeDecodeError) as exc:
            reason = type(exc).__name__
        if attempt:
            raise CommonsError(reason + " after one retry")
        time.sleep(delay)


def _commons(query, limit):
    params = dict(action="query", format="json", formatversion=2, prop="imageinfo",
                  iiprop="url|size|mime|extmetadata", iiextmetadatafilter="Artist|LicenseShortName|LicenseUrl")
    if query.startswith("File:"):
        params["titles"] = query
    else:
        params.update(generator="search", gsrnamespace=6, gsrsearch=query, gsrlimit=limit)
    request = Request(API + "?" + urlencode(params), headers={"User-Agent": AGENT})
    payload = _fetch(request)
    for page in payload.get("query", {}).get("pages", []):
        if not page.get("imageinfo"):
            continue
        info = page["imageinfo"][0]
        title = page["title"].removeprefix("File:")
        source = _url(info.get("descriptionurl"), "commons.wikimedia.org")
        media = _url(info.get("url"), "upload.wikimedia.org")
        mime = info.get("mime", "")
        if mime.startswith("audio/"):
            continue
        kind = ("video" if mime.startswith("video/") or (mime == "application/ogg" and info.get("width"))
                else KINDS.get(Path(title).suffix.lower()[1:]))
        if not (source and media and kind):
            continue
        def metadata(key):
            value = info.get("extmetadata", {}).get(key, {}).get("value", "")
            return " ".join(unescape(re.sub(r"<[^>]*>", " ", value)).split())[:500] or None
        duration = info.get("duration")
        if type(duration) not in (int, float) or not math.isfinite(duration) or duration <= 0:
            duration = None
        yield page.get("index", limit), dict(
            title=title, kind=kind, origin="commons", source=source, media_url=media,
            size=info.get("size"), mime=mime or None, duration=duration,
            creator=metadata("Artist"), license=metadata("LicenseShortName"),
            license_url=_url(metadata("LicenseUrl")))


def search(query, *, roots=(), online=False, limit=10, provider="youtube", urls=()):
    """Return candidate metadata. Online queries only contain the supplied terms."""
    if type(limit) is not int or not 1 <= limit <= 30:
        raise ValueError("Use a result limit between 1 and 30")
    if type(online) is not bool or not (roots or online):
        raise ValueError("Supply a reference folder or explicitly enable online search")
    if provider not in ("youtube","commons") or (urls and not (online and provider=="youtube")):
        raise ValueError("Select youtube or commons. Links require online YouTube verification.")
    exact = provider == "commons" and isinstance(query, str) and query.startswith("File:")
    if not isinstance(query, str) or len(query) > (250 if exact else 120) or not _terms(query):
        raise ValueError("Use a short subject and action, up to 120 characters")
    pattern = r"File:[^:/\\|@\x00-\x1f]+\.[\w]{2,5}" if exact else r"[\w '’-]+"
    if online and not re.fullmatch(pattern, query):
        raise ValueError("Use public search terms only, without paths, URLs or private details")
    if isinstance(roots, (str, Path)):
        roots = (roots,)
    terms = _terms(query)
    candidates, warnings = {}, []

    def add(name, item, index=0):
        matches = len(terms & _terms(name))
        if item["origin"] == "local" and not matches:
            return
        rank = (item["kind"] == "still", -matches, index, item["source"])
        key = item["source"]
        if key not in candidates or rank < candidates[key][0]:
            candidates[key] = rank, item

    for root in roots:
        for name, item in _local(root, warnings):
            add(name, item)
    hints = {}
    if online and provider == "youtube":
        import youtube_refs
        report = youtube_refs.search(query, urls=urls, limit=limit)
        hints = {key:report[key] for key in ("search_url","web_query") if key in report}
        warnings.extend(report["warnings"])
        for index, item in enumerate(report["results"],1):
            add(item["title"], item, index)
    elif online:
        try:
            # Search descriptions as well as titles. Try other formats if video is unavailable.
            hits = [] if exact else list(_commons(query + " filetype:video", limit))
            if not hits:
                hits = list(_commons(query, limit))
            for index, item in hits:
                add(item["title"], item, index)
            if not hits:
                warnings.append("No Commons candidates. Try a shorter action or a physical analogue.")
        except (CommonsError, ValueError, TypeError, AttributeError, KeyError, IndexError) as exc:
            reason = str(exc) if isinstance(exc, CommonsError) else "unexpected response"
            warnings.append(f"Commons search failed ({reason}). Local results remain available.")
    results = [item for _, item in sorted(candidates.values())[:limit]]
    return dict(query=query, results=results, warnings=warnings, **hints)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("query", help="Short subject and action, or exact public Commons File: title")
    cli.add_argument("--root", type=Path, action="append", default=[], help="Reference folder (repeatable)")
    cli.add_argument("--online", action="store_true", help="Enable public search or link verification")
    cli.add_argument("--provider", choices=("youtube","commons"), default="youtube")
    cli.add_argument("--url", action="append", default=[], help="Verify a YouTube candidate (repeatable)")
    cli.add_argument("--limit", type=int, default=10)
    cli.add_argument("--out", type=Path, help="Write to a new JSON file. Default is stdout.")
    args = cli.parse_args()
    try:
        result = search(args.query, roots=args.root, online=args.online, limit=args.limit,
                        provider=args.provider, urls=args.url)
        data = json.dumps(result, allow_nan=False, indent=2)
        if args.out:
            if args.out.suffix.lower() != ".json":
                raise ValueError("Choose a new .json report")
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x") as out:
                print(data, file=out)
        else:
            print(data)
    except (ValueError, OSError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
