"""Route search locally and retrieve a bounded set of Google results via SerpApi."""
from datetime import date
from http.client import HTTPException
import io
from itertools import islice
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

from PIL import Image, ImageOps


KEY_NAME = "SERPAPI_API_KEY"
SETUP = f"Set the Windows {KEY_NAME} environment variable to your SerpApi key, then reopen Gemma Live."
ENDPOINT = "https://serpapi.com/search.json"
QUERY_SCHEMA = {
    "type": "object",
    "properties": {"web": {"type": "string"}, "image": {"type": "string"}, "image_only": {"type": "boolean"}},
    "required": ["web", "image", "image_only"],
    "additionalProperties": False,
}


def api_key():
    return os.environ.get(KEY_NAME, "").strip()


def plan_search(messages, server_url):
    instructions = (
        f"Today is {date.today().isoformat()}. Classify the latest user's request for a local voice assistant. "
        "Output JSON with string fields web and image and a boolean image_only. "
        "Use an empty string for any search that isn't needed. "
        "Use web for explicit web lookups or for facts that need current information, including news, "
        "prices, schedules, weather, and recent events. Use image when the user asks to see or find an "
        "existing photo or image. Use both if the request needs both. Use neither for ordinary conversation, "
        "stable facts, local tasks, or image generation. "
        "Set image_only to true if showing the picture would fulfill the whole latest request. "
        "Set it to false if the user also asks a question or asks for an explanation, caption, or comparison. "
        "Use earlier turns only to resolve references. "
        "Return short public search terms only. Exclude credentials, private details and local paths. "
        "If the request is unclear or no public query can be formed, leave the fields empty."
    )
    context = []
    for message in messages[1:-1][-4:]:
        content = message["content"]
        if isinstance(content, list):
            content = " ".join(part["text"] for part in content if part["type"] == "text")
        if content:
            context.append({"role": message["role"], "content": content[:400]})
    current = [part for part in messages[-1]["content"] if part["type"] in ("text", "input_audio")
               and (part["type"] == "input_audio" or part["text"].strip())]
    if not current:
        return {}, False
    request = Request(f"{server_url}/v1/chat/completions", headers={"Content-Type": "application/json"},
                      data=json.dumps({
                          "model": "gemma", "stream": False, "temperature": 0,
                          "max_tokens": 180, "reasoning_effort": "none",
                          "chat_template_kwargs": {"enable_thinking": False},
                          "response_format": {"type": "json_object", "schema": QUERY_SCHEMA},
                          "messages": [{"role": "system", "content": instructions},
                                       {"role": "user", "content": [
                                           *([{"type": "text", "text": "Earlier turns for context: " + json.dumps(context)}]
                                             if context else []), *current]}],
                      }).encode("utf-8"))
    with urlopen(request, timeout=15) as response:
        result = json.loads(response.read(65536))
    queries = json.loads(result["choices"][0]["message"]["content"])
    if (not isinstance(queries, dict) or any(not isinstance(queries.get(kind), str) for kind in ("web", "image"))
            or not isinstance(queries.get("image_only"), bool)):
        raise ValueError("Invalid search decision")
    searches = {kind: " ".join(queries[kind].split()) for kind in ("web", "image")
                if queries[kind].strip() and len(queries[kind]) <= 300}
    return searches, queries["image_only"] and "image" in searches and "web" not in searches


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_url(url, limit, timeout):
    try:
        with build_opener(NoRedirects()).open(url, timeout=timeout) as response:
            body = response.read(limit + 1)
    except HTTPException:
        raise OSError("Incomplete search response") from None
    if len(body) > limit:
        raise ValueError("Response exceeds size limit")
    return body


def https_url(value):
    if not isinstance(value, str) or len(value) > 2048 or re.search(r"[\x00-\x20\\<>]", value):
        return False
    try:
        url = urlsplit(value)
        return url.scheme == "https" and bool(url.hostname) and url.username is None and url.port in (None, 443)
    except ValueError:
        return False


def search(engine, query, key):
    params = urlencode(dict(engine=engine, q=query, safe="active", api_key=key))
    result = json.loads(read_url(f"{ENDPOINT}?{params}", 2_000_000, 8))
    if not isinstance(result, dict) or result.get("error"):
        raise ValueError("Search provider returned an error")
    return result


def entries(result, field):
    rows = result.get(field)
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict) and https_url(row.get("link")) and isinstance(row.get("title"), str):
                title = " ".join(row["title"].split())[:200]
                if title:
                    yield row, {"title": title, "url": row["link"]}


def thumbnail(url):
    if not https_url(url):
        return None
    host = urlsplit(url).hostname
    if host != "serpapi.com" and not re.fullmatch(r"encrypted-tbn\d+\.gstatic\.com", host):
        return None
    try:
        raw = read_url(url, 1_000_000, 3)
        with Image.open(io.BytesIO(raw), formats=("JPEG", "PNG", "WEBP", "GIF")) as photo:
            if photo.width * photo.height > 12_000_000:
                return None
            photo = ImageOps.exif_transpose(photo)
            photo.thumbnail((640, 480))
            output = io.BytesIO()
            photo.convert("RGB").save(output, format="JPEG", quality=85)
            return output.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def lookup(queries, key):
    web = []
    image = None
    sources = []
    notices = []
    for kind, engine, label in (("web", "google", "Google Search"), ("image", "google_images", "Google Images")):
        if kind not in queries:
            continue
        if not key:
            return web, image, sources, ["Google Search needs a SerpApi key. " + SETUP]
        try:
            result = search(engine, queries[kind], key)
        except HTTPError as exc:
            code = exc.code
            exc.close()
            reason = ("the SerpApi search limit was reached" if code == 429 else
                      "SerpApi rejected the API key" if code in (401, 403) else "the service returned an error")
            notices.append(f"{label} was unavailable because {reason}.")
            continue
        except (OSError, ValueError) as exc:
            reason = exc.reason if isinstance(exc, URLError) else exc
            notices.append(f"{label} timed out." if isinstance(reason, TimeoutError) else
                           f"{label} is unavailable right now.")
            continue
        if kind == "web":
            seen = set()
            for row, source in entries(result, "organic_results"):
                snippet = row.get("snippet")
                if not isinstance(snippet, str) or not snippet.strip() or source["url"] in seen:
                    continue
                seen.add(source["url"])
                sources.append(source)
                web.append(dict(source, snippet=" ".join(snippet.split())[:650]))
                if len(web) == 5:
                    break
            if not web:
                notices.append("I couldn't find usable Google Search results.")
        else:
            for row, source in islice(entries(result, "images_results"), 3):
                image = thumbnail(row.get("thumbnail"))
                if image:
                    sources.append(dict(source, image=True))
                    break
            if not image:
                notices.append("I couldn't find a usable image preview.")
    return web, image, sources, notices
