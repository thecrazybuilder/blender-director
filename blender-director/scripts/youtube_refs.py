"""Locate YouTube motion studies. Only request metadata, never video streams."""
import argparse
from html import unescape
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


WEB = "https://www.youtube.com"
API = "https://youtube.googleapis.com/youtube/v3/search"
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")


class _Direct(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _read(endpoint, params, key=None):
    req = Request(endpoint + "?" + urlencode(params), headers={"Accept": "application/json"})
    if key:
        req.add_unredirected_header("X-Goog-Api-Key", key)
    try:
        with build_opener(_Direct()).open(req, timeout=7) as response:
            raw = response.read(1_000_001)
    except HTTPError as error:
        error.close()
        raise
    if len(raw) > 1_000_000:
        raise ValueError("Unexpected metadata size")
    data = json.loads(raw)
    if not isinstance(data, dict) or "error" in data:
        raise ValueError("Metadata unavailable")
    return data


def parse_url(url):
    """Return a validated ID and whole-second anchor. Discard all tracking parameters."""
    if not isinstance(url, str) or len(url) > 2048:
        raise ValueError("Expected a YouTube video URL")
    if VIDEO_ID.fullmatch(url):
        return url, 0
    parts = urlsplit(url)
    host = parts.netloc.lower()
    params = parse_qs(parts.query, keep_blank_values=True, max_num_fields=40)
    fragment = parse_qs(parts.fragment, keep_blank_values=True, max_num_fields=40)
    path = parts.path.rstrip("/")
    video = ""
    if host in ("youtu.be", "www.youtu.be"):
        video = path.removeprefix("/")
    elif host in ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"):
        if path == "/watch" and len(params.get("v", [])) == 1:
            video = params["v"][0]
        elif path.startswith(("/shorts/", "/embed/", "/live/")):
            video = path.split("/", 2)[2]
    if parts.scheme not in ("http", "https") or not VIDEO_ID.fullmatch(video):
        raise ValueError("Invalid YouTube video link")
    anchors = [t for spec in (params, fragment) for name in ("t", "start") for t in spec.get(name, [])]
    if not anchors:
        return video, 0
    match = re.fullmatch(r"(?:(\d{1,3})h)?(?:(\d{1,5})m)?(?:(\d{1,7})s?)?", anchors[0])
    if len(anchors) != 1 or not anchors[0] or not match:
        raise ValueError("Invalid YouTube start time")
    h, m, s = map(int, match.groups("0"))
    return video, h*3600 + m*60 + s


def _candidate(video, start, title, creator):
    if not isinstance(video, str) or not VIDEO_ID.fullmatch(video):
        raise ValueError("Invalid video ID")
    if not all(isinstance(x, str) and x.strip() for x in (title, creator)):
        raise ValueError("Missing video metadata")
    source = WEB + "/watch?v=" + video + (f"&t={start}s" if start else "")
    return dict(title=unescape(title).strip(), creator=unescape(creator).strip(),
                origin="youtube", kind="video", source=source, video_id=video,
                start_seconds=start, license=None, license_url=None, media_url=None,
                size=None, mime=None, duration=None)


def search(query, *, urls=(), limit=10):
    """Verify public links via oEmbed, or use a preconfigured YouTube API key for discovery."""
    if (not isinstance(query, str) or not re.fullmatch(r"[\w '’-]{1,120}", query)
            or not any(c.isalnum() for c in query)):
        raise ValueError("Use a short public subject and action without URLs or paths")
    if type(limit) is not int or not 1 <= limit <= 30:
        raise ValueError("Use a limit between 1 and 30")
    if isinstance(urls, str):
        urls = [urls]
    if not isinstance(urls, (list, tuple)) or len(urls) > 30:
        raise ValueError("Supply at most 30 YouTube links")
    results, warnings = [], []
    report = dict(query=query, results=results, warnings=warnings,
                  web_query="site:youtube.com/watch " + query,
                  search_url=WEB + "/results?" + urlencode({"search_query": query}))
    if urls:
        ids = {}
        for number, link in enumerate(urls, 1):
            try:
                video, start = parse_url(link)
                ids[video] = ids.get(video) or start
            except ValueError:
                warnings.append(f"Skipped invalid YouTube link {number}.")
        for video, start in ids.items():
            if len(results) >= limit:
                break
            try:
                info = _read(WEB + "/oembed", dict(url=WEB + "/watch?v=" + video, format="json"))
                results.append(_candidate(video, start, info.get("title"), info.get("author_name")))
            except (OSError, HTTPException, ValueError):
                warnings.append(f"Could not verify YouTube metadata for {video}. Check the watch page.")
        return report

    key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    if not key:
        warnings.append("Use web_query with web search or open search_url, then supply selected links via --url.")
        return report
    try:
        data = _read(API, dict(part="snippet", type="video", q=query, maxResults=limit), key)
        seen = set()
        for item in data["items"][:limit]:
            video = item["id"]["videoId"]
            snippet = item["snippet"]
            row = _candidate(video, 0, snippet["title"], snippet["channelTitle"])
            if key in json.dumps(row, ensure_ascii=False):
                raise ValueError("Unexpected metadata")
            if video not in seen:
                results.append(row)
                seen.add(video)
        if not results:
            warnings.append("No YouTube results. Try a broader action.")
    except (OSError, HTTPException, ValueError, KeyError, TypeError):
        # Never surface error text or request headers from the authenticated call.
        warnings.append("YouTube API search failed. Use web_query and verify links via --url.")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", help="Public search terms only")
    parser.add_argument("--url", action="append", default=[], help="YouTube link to verify (repeatable)")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--out", type=Path, help="New JSON path, otherwise stdout")
    args = parser.parse_args()
    try:
        data = json.dumps(search(args.query, urls=args.url, limit=args.limit), indent=2)
        if args.out:
            if args.out.suffix.lower() != ".json":
                raise ValueError("Choose a new .json report")
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x") as handle:
                print(data, file=handle)
        else:
            print(data)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
