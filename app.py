"""
NewsLens - News Website Analyzer
Uses ONLY BeautifulSoup (+ requests for HTTP) to scrape and analyze news websites.
"""

import time
import re
from flask import Flask, jsonify, render_template, request
from bs4 import BeautifulSoup
import requests

app = Flask(__name__)

# ── Target news sites ────────────────────────────────────────────────────────
NEWS_SITES = [
    {
        "name": "BBC News",
        "url": "https://www.bbc.com/news",
        "color": "#bb1919",
        "logo": "BBC"
    },
    {
        "name": "Reuters",
        "url": "https://www.reuters.com",
        "color": "#ff8000",
        "logo": "R"
    },
    {
        "name": "The Guardian",
        "url": "https://www.theguardian.com",
        "color": "#005689",
        "logo": "G"
    },
    {
        "name": "Al Jazeera",
        "url": "https://www.aljazeera.com",
        "color": "#e8b84b",
        "logo": "AJ"
    },
    {
        "name": "NPR News",
        "url": "https://www.npr.org/sections/news/",
        "color": "#4a90d9",
        "logo": "NPR"
    },
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


# ── Scraping helpers (BeautifulSoup only) ────────────────────────────────────

def fetch_soup(url: str, timeout: int = 10):
    """Fetch a URL and return (soup, elapsed_ms, status_code)."""
    try:
        t0 = time.time()
        resp = requests.get(url, headers=HEADERS, timeout=timeout)
        elapsed = round((time.time() - t0) * 1000)
        soup = BeautifulSoup(resp.text, "html.parser")
        return soup, elapsed, resp.status_code
    except Exception as exc:
        return None, 0, str(exc)


def extract_articles(soup: BeautifulSoup, base_url: str) -> list[dict]:
    """Extract article headlines + links from a soup using BS4 selectors."""
    articles = []
    seen_texts = set()

    # Strategy: look for <a> tags whose text looks like a headline
    # (between 15–200 chars, not nav/footer boilerplate)
    candidate_tags = soup.find_all("a", href=True)

    for tag in candidate_tags:
        text = tag.get_text(separator=" ", strip=True)
        href = tag["href"]

        # Basic filters
        if len(text) < 20 or len(text) > 250:
            continue
        if text.lower() in seen_texts:
            continue
        # Skip obvious nav links
        if any(kw in text.lower() for kw in ["cookie", "privacy", "sign in",
                                              "subscribe", "newsletter", "log in",
                                              "menu", "search", "skip to"]):
            continue

        # Must look like a news headline: not all caps, has spaces
        words = text.split()
        if len(words) < 3:
            continue

        # Resolve relative URLs
        if href.startswith("/"):
            from urllib.parse import urlparse
            parsed = urlparse(base_url)
            href = f"{parsed.scheme}://{parsed.netloc}{href}"
        elif not href.startswith("http"):
            continue

        seen_texts.add(text.lower())
        articles.append({"headline": text, "url": href})

        if len(articles) >= 12:
            break

    return articles


def extract_metadata(soup: BeautifulSoup) -> dict:
    """Extract SEO / Open Graph metadata using BS4."""
    meta = {}

    # Title
    title_tag = soup.find("title")
    meta["title"] = title_tag.get_text(strip=True) if title_tag else "N/A"

    # Description
    desc = soup.find("meta", attrs={"name": "description"}) or \
           soup.find("meta", attrs={"property": "og:description"})
    meta["description"] = desc["content"] if desc and desc.get("content") else "N/A"

    # Open Graph image
    og_image = soup.find("meta", attrs={"property": "og:image"})
    meta["og_image"] = bool(og_image)

    # Canonical URL
    canonical = soup.find("link", attrs={"rel": "canonical"})
    meta["canonical"] = bool(canonical)

    # RSS / Atom feed
    rss = soup.find("link", attrs={"type": "application/rss+xml"}) or \
          soup.find("link", attrs={"type": "application/atom+xml"})
    meta["has_rss"] = bool(rss)

    return meta


def count_images(soup: BeautifulSoup) -> int:
    return len(soup.find_all("img"))


def count_videos(soup: BeautifulSoup) -> int:
    return len(soup.find_all(["video", "iframe"]))


def detect_ads(soup: BeautifulSoup) -> dict:
    """Heuristic ad detection purely via BS4."""
    ad_signals = 0
    details = []

    ad_classes = ["ad", "ads", "advertisement", "advert", "sponsored",
                  "dfp", "gpt-ad", "banner-ad", "promo"]
    for cls in ad_classes:
        found = soup.find_all(class_=re.compile(cls, re.I))
        if found:
            ad_signals += len(found)
            details.append(f"{len(found)}×.{cls}")

    ad_ids = soup.find_all(id=re.compile(r"(ad|advert|banner|sponsor)", re.I))
    ad_signals += len(ad_ids)

    # Sponsored / promoted text
    sponsored_text = soup.find_all(
        string=re.compile(r"\b(sponsored|advertisement|promoted)\b", re.I)
    )
    ad_signals += len(sponsored_text)

    return {
        "count": ad_signals,
        "high": ad_signals > 10,
        "medium": 3 < ad_signals <= 10,
        "low": ad_signals <= 3,
        "label": "Heavy" if ad_signals > 10 else ("Moderate" if ad_signals > 3 else "Light"),
    }


def detect_paywall(soup: BeautifulSoup) -> bool:
    signals = soup.find_all(
        string=re.compile(r"\b(subscribe|paywall|premium|members only|sign up to read)\b", re.I)
    )
    return len(signals) >= 2


def count_external_links(soup: BeautifulSoup, base_domain: str) -> dict:
    all_links = soup.find_all("a", href=True)
    internal = external = 0
    for a in all_links:
        href = a["href"]
        if href.startswith("http") and base_domain not in href:
            external += 1
        else:
            internal += 1
    return {"internal": internal, "external": external}


def measure_content_density(soup: BeautifulSoup) -> dict:
    """Text-to-HTML ratio as a content quality signal."""
    raw_html_len = len(str(soup))
    text = soup.get_text(separator=" ", strip=True)
    text_len = len(text)
    ratio = round((text_len / raw_html_len) * 100, 1) if raw_html_len else 0
    return {
        "html_kb": round(raw_html_len / 1024, 1),
        "text_chars": text_len,
        "ratio_pct": ratio,
    }


# ── Pro/Con engine ────────────────────────────────────────────────────────────

def generate_pros_cons(data: dict) -> dict:
    pros = []
    cons = []

    # Load speed
    ms = data["load_ms"]
    if ms < 2000:
        pros.append(f"Fast page load ({ms} ms) — great for readers")
    elif ms < 4000:
        pros.append(f"Acceptable load speed ({ms} ms)")
    else:
        cons.append(f"Slow load time ({ms} ms) — may frustrate users")

    # Article count
    count = data["article_count"]
    if count >= 10:
        pros.append(f"Rich homepage with {count} headlines — broad coverage")
    elif count >= 5:
        pros.append(f"{count} articles found — moderate content density")
    else:
        cons.append(f"Only {count} articles detected — sparse homepage")

    # Metadata quality
    m = data["metadata"]
    if m.get("og_image"):
        pros.append("Uses Open Graph image tags — good social sharing")
    else:
        cons.append("Missing Open Graph image — poor social preview")

    if m.get("canonical"):
        pros.append("Canonical URLs present — good for SEO hygiene")
    else:
        cons.append("No canonical URL tag — potential duplicate content issues")

    if m.get("has_rss"):
        pros.append("Provides RSS/Atom feed — supports news aggregators")
    else:
        cons.append("No RSS feed detected — harder to follow via feed readers")

    if m.get("description") != "N/A":
        pros.append("Meta description present — better search engine snippets")

    # Ad load
    ads = data["ads"]
    if ads["low"]:
        pros.append("Light ad presence — clean, reader-friendly experience")
    elif ads["medium"]:
        cons.append("Moderate ad density — some distraction for readers")
    else:
        cons.append("Heavy ad load — could degrade reading experience")

    # Paywall
    if data["paywall"]:
        cons.append("Paywall/subscription signals detected — limited free access")
    else:
        pros.append("No paywall detected — content appears freely accessible")

    # Media richness
    if data["image_count"] > 10:
        pros.append(f"Visually rich ({data['image_count']} images) — engaging layout")
    elif data["image_count"] < 3:
        cons.append("Few images — text-heavy, less engaging visually")

    if data["video_count"] > 0:
        pros.append(f"Video content present ({data['video_count']} embeds)")

    # Content density
    density = data["content_density"]
    if density["ratio_pct"] > 20:
        pros.append(f"High text-to-HTML ratio ({density['ratio_pct']}%) — content-focused page")
    elif density["ratio_pct"] < 8:
        cons.append(f"Low text density ({density['ratio_pct']}%) — heavy on markup/scripts vs content")

    # External links
    links = data["links"]
    if links["external"] > 20:
        cons.append(f"High external link count ({links['external']}) — many outbound redirects")
    elif links["external"] > 0:
        pros.append(f"Cites external sources ({links['external']} links) — transparency signal")

    return {"pros": pros, "cons": cons}


# ── Analysis pipeline ─────────────────────────────────────────────────────────

def analyze_site(site: dict) -> dict:
    from urllib.parse import urlparse
    url = site["url"]
    domain = urlparse(url).netloc

    soup, load_ms, status = fetch_soup(url)

    if soup is None:
        return {
            "name": site["name"],
            "url": url,
            "color": site["color"],
            "logo": site["logo"],
            "error": str(status),
            "articles": [],
            "pros": [],
            "cons": ["Could not reach website — check connectivity"],
            "stats": {},
        }

    articles = extract_articles(soup, url)
    metadata = extract_metadata(soup)
    ads = detect_ads(soup)
    paywall = detect_paywall(soup)
    image_count = count_images(soup)
    video_count = count_videos(soup)
    links = count_external_links(soup, domain)
    density = measure_content_density(soup)

    analysis_data = {
        "load_ms": load_ms,
        "article_count": len(articles),
        "metadata": metadata,
        "ads": ads,
        "paywall": paywall,
        "image_count": image_count,
        "video_count": video_count,
        "links": links,
        "content_density": density,
    }

    pros_cons = generate_pros_cons(analysis_data)

    return {
        "name": site["name"],
        "url": url,
        "color": site["color"],
        "logo": site["logo"],
        "articles": articles,
        "pros": pros_cons["pros"],
        "cons": pros_cons["cons"],
        "stats": {
            "load_ms": load_ms,
            "article_count": len(articles),
            "image_count": image_count,
            "video_count": video_count,
            "ad_label": ads["label"],
            "paywall": paywall,
            "html_kb": density["html_kb"],
            "text_ratio": density["ratio_pct"],
            "external_links": links["external"],
            "has_rss": metadata["has_rss"],
            "metadata_title": metadata["title"][:60] + "..." if len(metadata["title"]) > 60 else metadata["title"],
        },
    }


# ── Routes ────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html", sites=NEWS_SITES)


@app.route("/api/analyze")
def analyze_all():
    results = []
    for site in NEWS_SITES:
        results.append(analyze_site(site))
    return jsonify(results)


@app.route("/api/analyze/<int:site_index>")
def analyze_one(site_index: int):
    if site_index < 0 or site_index >= len(NEWS_SITES):
        return jsonify({"error": "Invalid site index"}), 404
    return jsonify(analyze_site(NEWS_SITES[site_index]))


if __name__ == "__main__":
    app.run(debug=True, port=5000)