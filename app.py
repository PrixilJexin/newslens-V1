import time
from flask import Flask, jsonify, render_template, request
from bs4 import BeautifulSoup
import requests

app = Flask(__name__)

# ── Target news sites with Topic Mapping ─────────────────────────────────────
NEWS_SITES = [
    {
        "name": "BBC News",
        "color": "#bb1919",
        "logo": "BBC",
        "base": "https://www.bbc.com",
        "paths": {
            "all": "/news",
            "business": "/news/business",
            "politics": "/news/politics",
            "war": "/news/world",
            "finance": "/news/business",
            "healthcare": "/news/health"
        }
    },
    {
        "name": "Reuters",
        "color": "#ff8000",
        "logo": "R",
        "base": "https://www.reuters.com",
        "paths": {
            "all": "/",
            "business": "/business",
            "politics": "/world/politics",
            "war": "/world",
            "finance": "/finance",
            "healthcare": "/business/healthcare-pharmaceuticals"
        }
    },
    {
        "name": "The Guardian",
        "color": "#005689",
        "logo": "G",
        "base": "https://www.theguardian.com",
        "paths": {
            "all": "/international",
            "business": "/business",
            "politics": "/politics",
            "war": "/world",
            "finance": "/business/stock-markets",
            "healthcare": "/society/health"
        }
    },
    {
        "name": "Al Jazeera",
        "color": "#e8b84b",
        "logo": "AJ",
        "base": "https://www.aljazeera.com",
        "paths": {
            "all": "/news",
            "business": "/economy",
            "politics": "/news",
            "war": "/where/ukraine",
            "finance": "/economy",
            "healthcare": "/search/health"
        }
    },
    {
        "name": "NPR News",
        "color": "#4a90d9",
        "logo": "NPR",
        "base": "https://www.npr.org",
        "paths": {
            "all": "/sections/news/",
            "business": "/sections/business/",
            "politics": "/sections/politics/",
            "war": "/sections/world/",
            "finance": "/sections/economy/",
            "healthcare": "/sections/health/"
        }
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


# ── Scraping helpers ─────────────────────────────────────────────────────────

def fetch_soup(url: str, timeout: int = 20):
    try:
        t0 = time.time()
        resp = requests.get(url, headers=HEADERS, timeout=timeout)
        elapsed = round((time.time() - t0) * 1000)
        soup = BeautifulSoup(resp.text, "html.parser")
        return soup, elapsed, resp.status_code
    except Exception as exc:
        return None, 0, str(exc)


def extract_articles(soup: BeautifulSoup, base_url: str) -> list[dict]:
    articles = []
    seen_texts = set()
    candidate_tags = soup.find_all("a", href=True)

    for tag in candidate_tags:
        text = tag.get_text(separator=" ", strip=True)
        href = tag["href"]

        if len(text) < 25 or len(text) > 300:
            continue
        if text.lower() in seen_texts:
            continue
        if any(kw in text.lower() for kw in ["cookie", "privacy", "sign in", "subscribe", "newsletter", "log in", "menu", "search", "skip to content"]):
            continue

        words = text.split()
        if len(words) < 4:
            continue

        if href.startswith("/"):
            from urllib.parse import urlparse
            parsed = urlparse(base_url)
            href = f"{parsed.scheme}://{parsed.netloc}{href}"
        elif not href.startswith("http"):
            continue

        seen_texts.add(text.lower())
        articles.append({"headline": text, "url": href})
        if len(articles) >= 20: # Slightly more headlines for a purely aggregator view
            break

    return articles


# ── Analysis pipeline ─────────────────────────────────────────────────────────

def scrape_site(site: dict, topic: str) -> dict:
    url = site["base"] + site["paths"].get(topic, site["paths"]["all"])
    soup, load_ms, status = fetch_soup(url)

    if soup is None:
        return {
            "name": site["name"],
            "url": url,
            "color": site["color"],
            "logo": site["logo"],
            "error": str(status),
            "articles": [],
            "stats": {},
        }

    articles = extract_articles(soup, url)

    return {
        "name": site["name"],
        "url": url,
        "color": site["color"],
        "logo": site["logo"],
        "articles": articles,
        "stats": {
            "load_ms": load_ms,
            "article_count": len(articles),
            "topic": topic,
        },
    }


# ── Routes ────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/analyze")
def analyze_all():
    topic = request.args.get("topic", "all")
    results = []
    for site in NEWS_SITES:
        results.append(scrape_site(site, topic))
    return jsonify(results)


if __name__ == "__main__":
    app.run(debug=True, port=5000)
