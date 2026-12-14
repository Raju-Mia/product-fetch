#!/usr/bin/env python3
"""
WooCommerce product scraper -> JSON (example-schema) and/or CSV

Reads settings from root `config.json` by default (URL, pages, format, delay,
output_dir) or accepts CLI flags, follows listing pagination, scrapes each
product page, and saves uniquely named output files inside `data/download/`.

Install:
    pip install -r requirements.txt

Usage:
    python product_scraper_csv.py                        # uses config.json
    python product_scraper_csv.py URL --pages 1          # first page only
    python product_scraper_csv.py URL --pages all --format both
    python product_scraper_csv.py URL --pages 2-4 --format json
"""
import argparse
import csv
import json
import os
import random
import re
import secrets
import sys
import time
from datetime import datetime
from urllib.parse import urlparse, urljoin

import requests
from bs4 import BeautifulSoup

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
DEFAULT_OUTPUT_DIR = os.path.join(BASE_DIR, "data", "download")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,image/apng,*/*;q=0.8"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "max-age=0",
    "Upgrade-Insecure-Requests": "1",
    "Sec-CH-UA": '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
    "Sec-CH-UA-Mobile": "?0",
    "Sec-CH-UA-Platform": '"Linux"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
}

session = requests.Session()
session.headers.update(HEADERS)

CSV_FIELDS = [
    "serial", "title", "price", "discounted_price", "brand",
    "short_description", "description", "features", "questions",
    "stock_quantity", "stock_available", "low_stock_threshold",
    "sku", "model", "barcode", "search_keywords", "weight", "material",
    "made_in", "warranty", "delivery_timescale", "special_tag",
    "tags", "colors", "is_active", "is_featured", "package_item",
    "cod_available", "emi_available", "return_available", "out_of_stock",
    "free_delivery", "is_color_selected", "is_exchange_available",
    "is_warranty", "is_variant_available", "free_delivery_amount",
    "category", "image_url", "product_url",
]

SKIP_LINK_MARKERS = (
    "add-to-cart=",
    "/cart/",
    "/checkout/",
    "/my-account/",
    "#respond",
)


# ---------------------------------------------------------------- helpers
_rate_limit_hits = 0
_use_browser = False
_pw_instance = None
_pw_browser = None
_pw_page = None


def init_browser():
    global _pw_instance, _pw_browser, _pw_page
    if _pw_page is not None:
        return True
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False
    _pw_instance = sync_playwright().start()
    _pw_browser = _pw_instance.chromium.launch(headless=True)
    ctx = _pw_browser.new_context(
        user_agent=HEADERS["User-Agent"],
        viewport={"width": 1280, "height": 800},
    )
    _pw_page = ctx.new_page()
    return True


def close_browser():
    global _pw_instance, _pw_browser, _pw_page
    try:
        if _pw_browser:
            _pw_browser.close()
        if _pw_instance:
            _pw_instance.stop()
    except Exception:
        pass
    _pw_page = _pw_browser = _pw_instance = None


def get_with_browser(url):
    if not init_browser():
        return None
    try:
        _pw_page.goto(url, wait_until="networkidle", timeout=45000)
        _pw_page.wait_for_timeout(1200)
        return BeautifulSoup(_pw_page.content(), "html.parser")
    except Exception as exc:
        print(f"[warn] Browser fetch failed for {url}: {exc}")
        return None


def sleep_with_jitter(delay):
    time.sleep(max(0.1, delay + random.uniform(0.2, 0.8)))


def get(url, retries=3):
    global _rate_limit_hits
    if _use_browser:
        return get_with_browser(url)
    for i in range(retries):
        try:
            r = session.get(url, timeout=30)
            if r.status_code == 200:
                # Pass raw bytes so BeautifulSoup respects HTML <meta charset>
                return BeautifulSoup(r.content, "html.parser")
            if r.status_code == 404:
                print(f"[warn] 404 Not Found: {url}")
                return None
            if r.status_code == 429:
                _rate_limit_hits += 1
                if i == retries - 1:
                    print(f"[warn] 429 Rate limited on {url}; skipping and continuing.")
                    return None
                retry_after = r.headers.get("Retry-After", "").strip()
                wait = int(retry_after) if retry_after.isdigit() else 10 * (i + 1)
                print(f"[warn] 429 Rate limited on {url}, waiting {wait}s...")
                time.sleep(wait)
                continue
            if i == retries - 1:
                print(f"[warn] HTTP {r.status_code} for {url}")
        except requests.RequestException as exc:
            if i == retries - 1:
                print(f"[warn] Request failed for {url}: {exc}")
        time.sleep(2 * (i + 1))
    return None


def clean(s):
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", s or "")).strip()


def txt(el, sep=" "):
    return clean(el.get_text(sep, strip=True)) if el else ""


def block_text(el):
    """Text with line breaks kept between paragraphs/list items."""
    return clean(el.get_text("\n", strip=True)) if el else ""


def clean_html_fragment(el):
    """Return clean inner HTML for long description matching example schema."""
    if not el:
        return ""
    frag = BeautifulSoup(str(el), "html.parser")
    root = frag.find()
    if not root:
        return ""
    for tag in root.select("script, style, noscript"):
        tag.decompose()
    first_h = root.find(["h2", "h3"])
    if first_h and txt(first_h).lower() in {"description", "product description"}:
        first_h.decompose()
    return "".join(str(c) for c in root.contents).strip()


def clean_price_text(el):
    """Strip WooCommerce screen-reader-only text before reading price digits."""
    if not el:
        return ""
    frag = BeautifulSoup(str(el), "html.parser")
    for sr in frag.select(".screen-reader-text"):
        sr.decompose()
    return frag.get_text(" ", strip=True)


def price_number(el):
    """'৳1,250' -> '1250' (keeps decimals if present)."""
    text = clean_price_text(el)
    if not text:
        return ""
    m = re.search(r"[\d,]+(?:\.\d+)?", text)
    return m.group(0).replace(",", "") if m else ""


def extract_json_ld_product(soup):
    """Extract Product JSON-LD dict if present on the page."""
    for script in soup.select('script[type="application/ld+json"]'):
        raw = script.string or script.get_text()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        items = data.get("@graph", [data]) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        for item in items:
            if not isinstance(item, dict):
                continue
            t = item.get("@type", "")
            if t == "Product" or (isinstance(t, list) and "Product" in t):
                return item
    return {}


def parse_pages_spec(spec):
    """
    Parse page limit specification into (start_page, end_page).
      1 / "1"      -> (1, 1)
      "all" / None -> (1, None)
      3 / "3"      -> (1, 3)
      "2-5"        -> (2, 5)
    """
    if spec is None:
        return 1, None
    s = str(spec).strip().lower()
    if s in {"", "all", "0", "none"}:
        return 1, None
    if "-" in s:
        parts = s.split("-", 1)
        if parts[0].strip().isdigit() and parts[1].strip().isdigit():
            start, end = int(parts[0].strip()), int(parts[1].strip())
            if 1 <= start <= end:
                return start, end
        raise ValueError(f"Invalid page range: {spec!r} (expected e.g. '2-5')")
    if s.isdigit():
        n = int(s)
        return (1, None) if n <= 0 else (1, n)
    raise ValueError(f"Invalid pages value: {spec!r} (use 1, 'all', N, or 'start-end')")


# ------------------------------------------------------------- listing side
def normalize_product_url(base_url, href):
    full = urljoin(base_url, href.split("#")[0].strip())
    if any(marker in full.lower() for marker in SKIP_LINK_MARKERS):
        return None
    return full


def links_from_json_ld_and_next_data(soup, page_url):
    """Extract product URLs from JSON-LD ItemList or Next.js __NEXT_DATA__."""
    found = []
    # 1. JSON-LD ItemList
    for script in soup.select('script[type="application/ld+json"]'):
        raw = script.string or script.get_text()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        items = data.get("@graph", [data]) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        for item in items:
            if isinstance(item, dict) and item.get("@type") == "ItemList":
                for el in item.get("itemListElement") or []:
                    u = el.get("url") or (el.get("item") or {}).get("@id") or (el.get("item") or {}).get("url") if isinstance(el, dict) else None
                    if u:
                        nu = normalize_product_url(page_url, u)
                        if nu:
                            found.append(nu)

    # 2. Next.js __NEXT_DATA__
    nd = soup.find("script", id="__NEXT_DATA__")
    if nd and (nd.string or nd.get_text()):
        try:
            nd_json = json.loads(nd.string or nd.get_text())
            text_dump = json.dumps(nd_json)
            for slug in re.findall(r'"slug"\s*:\s*"([a-zA-Z0-9_-]{3,})"', text_dump):
                found.append(urljoin(page_url, f"/products/{slug}"))
        except Exception:
            pass
    return found


def product_links_from_listing(soup, page_url):
    links = []
    cards = soup.select(
        "ul.products li.product, .products .product, li.product, div.product, "
        "[class*='product-card'], [class*='ProductCard']"
    )
    for card in cards:
        chosen = None
        for sel in (
            "a.woocommerce-LoopProduct-link", "h2 a", "h3 a",
            "a[href*='/product/']", "a[href*='/products/']", "a[href*='/p/']", "a[href]"
        ):
            for a in card.select(sel):
                if a.get("href"):
                    u = normalize_product_url(page_url, a["href"])
                    if u and urlparse(u).path.rstrip("/") not in {"", "/product", "/products", "/p"}:
                        chosen = u
                        break
            if chosen:
                break
        if chosen:
            links.append(chosen)

    if not links:  # fallback for custom themes / Laravel / Next.js storefronts
        main_area = soup.select_one("main, #main, #primary, .site-main, #__next") or soup
        for a in main_area.select(
            "a[href*='/product/'], a[href*='/products/'], a[href*='/p/'], a[href*='/item/']"
        ):
            u = normalize_product_url(page_url, a["href"])
            if u and urlparse(u).path.rstrip("/") not in {"", "/product", "/products", "/p", "/item"}:
                links.append(u)

    if not links:
        links.extend(links_from_json_ld_and_next_data(soup, page_url))

    seen, out = set(), []
    for u in links:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def next_page_url(soup, page_url):
    nxt = soup.select_one(
        "a.next.page-numbers, .woocommerce-pagination a.next, link[rel='next'], "
        "a[rel='next'], a[aria-label*='Next']"
    )
    if nxt and nxt.get("href"):
        return urljoin(page_url, nxt["href"])
    for a in soup.select(".pagination a[href], nav a[href*='page=']"):
        label = txt(a).lower()
        if label.startswith("next") or label in {"›", "»"}:
            return urljoin(page_url, a["href"])
    return None


def collect_links(start_url, start_page=1, end_page=None, delay=1.0):
    all_links, seen = [], set()
    url, page_no = start_url, 1
    while url and (end_page is None or page_no <= end_page):
        soup = get(url)
        if soup is None:
            break
        page_links = product_links_from_listing(soup, url)
        if not page_links:
            break

        if page_no >= start_page:
            added = 0
            for u in page_links:
                if u not in seen:
                    seen.add(u)
                    all_links.append(u)
                    added += 1
            print(f"[list] page {page_no}: +{added} (total {len(all_links)})")
        else:
            print(f"[list] page {page_no}: skipped (waiting for page {start_page})")

        nxt = next_page_url(soup, url)
        if not nxt or (end_page is not None and page_no >= end_page):
            break
        url = nxt
        page_no += 1
        time.sleep(delay)
    return all_links


# ------------------------------------------------------------- product side
def parse_field_from_text(s, labels):
    pattern = r"(?:{})\s*[:\-]\s*([^\n]+)".format("|".join(labels))
    m = re.search(pattern, s, re.I)
    return m.group(1).strip() if m else ""


def find_attr(attrs, *keywords):
    for key, val in attrs:
        kl = key.lower()
        if any(kw in kl for kw in keywords):
            return val
    return ""


def parse_questions(soup):
    questions = []
    for item in soup.select(".faq-item, .wc-faq-item, .accordion-item"):
        q = txt(item.select_one(".faq-question, .accordion-title, .accordion-header, summary, h3, h4"))
        a = txt(item.select_one(".faq-answer, .accordion-content, .accordion-body, p"))
        if q and a:
            questions.append({"key": q, "value": a})
    return questions


def parse_colors(soup, attrs):
    colors_raw = find_attr(attrs, "color", "colour")
    if colors_raw:
        return [c.strip() for c in re.split(r"[,|/]", colors_raw) if c.strip()]
    opts = []
    for opt in soup.select("select[name*='color'] option, select[id*='color'] option"):
        val = opt.get("value", "").strip()
        label = txt(opt)
        if val and label and "choose" not in label.lower():
            opts.append(label)
    return opts


def parse_stock(soup, ld):
    stock_el = soup.select_one("p.stock, .stock")
    stock_text = txt(stock_el)
    is_out = False

    if stock_el and "out-of-stock" in (stock_el.get("class") or []):
        is_out = True
    if "out of stock" in stock_text.lower() or "unavailable" in stock_text.lower():
        is_out = True
    if soup.select_one(".product.outofstock, div.outofstock, li.outofstock"):
        is_out = True

    offers = ld.get("offers")
    if isinstance(offers, list) and offers:
        offers = offers[0]
    if isinstance(offers, dict):
        avail = str(offers.get("availability", ""))
        if "OutOfStock" in avail:
            is_out = True

    qty_match = re.search(r"\d+", stock_text)
    if is_out:
        qty = "0"
    elif qty_match:
        qty = qty_match.group(0)
    else:
        qty = ""

    return qty, is_out


def parse_product(url):
    soup = get(url)
    if soup is None:
        return None

    ld = extract_json_ld_product(soup)

    # title
    title = txt(soup.select_one("h1.product_title, h1.entry-title, h1.pd-title, h1"))
    if not title:
        og_t = soup.find("meta", attrs={"property": "og:title"})
        title = clean(og_t["content"]) if og_t and og_t.get("content") else str(ld.get("name", ""))

    # price & discounted_price
    price_el = soup.select_one(".summary p.price, .summary span.price, p.price, span.price")
    regular = sale = ""
    if price_el:
        d, ins = price_el.find("del"), price_el.find("ins")
        if d and ins:
            regular, sale = price_number(d), price_number(ins)
        else:
            first_amt = price_el.select_one(".woocommerce-Price-amount")
            regular = price_number(first_amt or price_el)
    if not regular:
        old_el = soup.select_one(".pd-price-old")
        now_el = soup.select_one(".pd-price-now")
        if old_el and now_el:
            regular, sale = price_number(old_el), price_number(now_el)
        elif now_el:
            regular = price_number(now_el)
    if not regular:
        offers = ld.get("offers")
        if isinstance(offers, list) and offers:
            offers = offers[0]
        if isinstance(offers, dict) and offers.get("price") is not None:
            regular = str(offers["price"])

    # attributes -> features
    attrs = []
    seen_keys = set()
    for row in soup.select(
        ".woocommerce-product-attributes tr, table.shop_attributes tr, "
        ".pd-desc-content table tr, table.table-bordered tr"
    ):
        k, v = row.find("th"), row.find("td")
        if not (k and v):
            tds = row.find_all("td")
            if len(tds) >= 2:
                k, v = tds[0], tds[1]
        if k and v:
            key_s, val_s = txt(k), txt(v)
            if key_s and key_s not in seen_keys:
                seen_keys.add(key_s)
                attrs.append((key_s, val_s))
    features = [{"key": k, "value": v} for k, v in attrs]

    # descriptions
    short_el = soup.select_one(
        ".woocommerce-product-details__short-description, .product-short-description"
    )
    short_desc = block_text(short_el)
    if not short_desc:
        md = soup.find("meta", attrs={"name": "description"})
        if md and md.get("content"):
            short_desc = clean(md["content"])
    long_el = soup.select_one(
        "#tab-description, .woocommerce-Tabs-panel--description, .product-description, .pd-desc-content"
    )
    desc_html = clean_html_fragment(long_el)
    long_text = block_text(long_el)
    combined_text = f"{short_desc}\n{long_text}"

    # specific fields from attributes or description text
    made_in = find_attr(attrs, "origin", "made in", "country") or parse_field_from_text(
        combined_text, ["Origin", "Made in", "Country"]
    )
    weight = find_attr(attrs, "weight") or parse_field_from_text(combined_text, ["Weight", "Net Weight"])
    material = find_attr(attrs, "material") or parse_field_from_text(combined_text, ["Material"])
    model = find_attr(attrs, "model") or parse_field_from_text(combined_text, ["Model"])
    barcode = find_attr(attrs, "barcode", "ean", "upc", "gtin", "isbn")
    warranty = find_attr(attrs, "warranty", "guarantee") or parse_field_from_text(
        combined_text, ["Warranty", "Guarantee"]
    )
    delivery_timescale = find_attr(attrs, "delivery", "shipping time")

    # brand (check product attributes & product-scoped brand elements, never global nav)
    brand_el = soup.select_one(
        ".product_meta a[href*='/brand/'], .posted_in a[href*='/brand/'], "
        ".summary a[href*='/brand/'], .wd-product-brands a, .product-brands a"
    )
    brand_val = find_attr(attrs, "brand") or txt(brand_el)
    if not brand_val and isinstance(ld.get("brand"), dict):
        brand_val = clean(ld["brand"].get("name", ""))
    brand = brand_val or None

    # categories & tags
    cats = [txt(a) for a in soup.select(".posted_in a[href*='product-category']")]
    tags = [txt(a) for a in soup.select(".tagged_as a") if txt(a)]

    # search_keywords
    mk = soup.find("meta", attrs={"name": "keywords"})
    search_keywords = clean(mk["content"]) if mk and mk.get("content") else ", ".join(tags)

    # sku
    sku = txt(soup.select_one(".sku")) or find_attr(attrs, "sku") or str(ld.get("sku", "") or "")

    # image_url
    img = soup.select_one(".woocommerce-product-gallery__image a, .woocommerce-product-gallery img")
    image_url = ""
    if img:
        image_url = (
            img.get("href")
            or img.get("data-large_image")
            or img.get("data-src")
            or img.get("data-lazy-src")
            or img.get("src")
            or ""
        )
    if not image_url:
        og_img = soup.find("meta", attrs={"property": "og:image"})
        if og_img and og_img.get("content"):
            image_url = og_img["content"].strip()

    stock_qty, out_of_stock = parse_stock(soup, ld)
    colors = parse_colors(soup, attrs)
    questions = parse_questions(soup)
    is_variant = bool(soup.select_one("form.variations_form, select[name^='attribute_']"))
    special_tag = "sale" if (sale and soup.select_one(".onsale, .pd-price-old")) else ""

    return {
        "title": title,
        "price": regular,
        "discounted_price": sale,
        "brand": brand,
        "short_description": short_desc,
        "description": desc_html,
        "features": features,
        "questions": questions,
        "stock_quantity": stock_qty,
        "stock_available": stock_qty,
        "low_stock_threshold": "",
        "sku": sku,
        "model": model,
        "barcode": barcode,
        "search_keywords": search_keywords,
        "weight": weight,
        "material": material,
        "made_in": made_in,
        "warranty": warranty,
        "delivery_timescale": delivery_timescale,
        "special_tag": special_tag,
        "tags": tags,
        "colors": colors,
        "is_active": True,
        "is_featured": False,
        "package_item": False,
        "cod_available": False,
        "emi_available": False,
        "return_available": False,
        "out_of_stock": out_of_stock,
        "free_delivery": False,
        "is_color_selected": bool(colors),
        "is_exchange_available": False,
        "is_warranty": bool(warranty),
        "is_variant_available": is_variant,
        "free_delivery_amount": "",
        "_meta": {
            "category": " | ".join(cats),
            "image_url": image_url,
            "product_url": url,
        },
    }


def format_json_item(item, include_source_meta=False):
    out = {k: v for k, v in item.items() if k != "_meta"}
    if include_source_meta:
        out.update(item["_meta"])
    return out


def format_csv_row(item, serial):
    meta = item["_meta"]
    row = {k: v for k, v in item.items() if k != "_meta"}
    row["serial"] = serial
    row["brand"] = item["brand"] or ""
    row["features"] = json.dumps(item["features"], ensure_ascii=False) if item["features"] else "[]"
    row["questions"] = json.dumps(item["questions"], ensure_ascii=False) if item["questions"] else "[]"
    row["tags"] = ", ".join(item["tags"])
    row["colors"] = ", ".join(item["colors"])
    row["category"] = meta["category"]
    row["image_url"] = meta["image_url"]
    row["product_url"] = meta["product_url"]
    return row


# -------------------------------------------------------------------- main
def url_slug(url):
    parts = [p for p in urlparse(url).path.split("/") if p]
    raw = parts[-1] if parts else urlparse(url).netloc
    return re.sub(r"[^A-Za-z0-9_-]+", "_", raw).strip("_") or "products"


def build_output_paths(url, output_dir, out=None, fmt="json"):
    os.makedirs(output_dir, exist_ok=True)
    if out:
        base_path = out if os.path.dirname(out) else os.path.join(output_dir, out)
        stem, _ext = os.path.splitext(base_path)
    else:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        rand_id = secrets.token_hex(3)
        stem = os.path.join(output_dir, f"{url_slug(url)}_{stamp}_{rand_id}")

    os.makedirs(os.path.dirname(stem) or ".", exist_ok=True)
    paths = {}
    if fmt in {"json", "both"}:
        paths["json"] = f"{stem}.json"
    if fmt in {"csv", "both"}:
        paths["csv"] = f"{stem}.csv"
    return paths


def load_config(path):
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        raw = f.read()
    # Allow // line comments in config.json without breaking JSON parsing
    cleaned = "\n".join(
        line for line in raw.splitlines() if not line.lstrip().startswith("//")
    )
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        sys.exit(f"Invalid config format in {path}: expected a JSON object.")
    return data


def save_json_file(path, items):
    with open(path, "w", encoding="utf-8") as jf:
        json.dump(items, jf, ensure_ascii=False, indent=2)


def main():
    ap = argparse.ArgumentParser(description="Scrape WooCommerce products to JSON/CSV")
    ap.add_argument("url", nargs="?", help="Listing page link (overrides config.json)")
    ap.add_argument("--config", default=DEFAULT_CONFIG_PATH, help="Path to config.json")
    ap.add_argument("--pages", default=None, help="Pages to fetch: 1, all, N, or start-end (e.g. 2-5)")
    ap.add_argument("--max-pages", type=int, default=None, help="Alias for --pages N")
    ap.add_argument("--format", dest="fmt", choices=["csv", "json", "both"], default=None,
                    help="Output format: json, csv, or both")
    ap.add_argument("--delay", type=float, default=None, help="Seconds between requests")
    ap.add_argument("--out", default=None, help="Optional output file path/name")
    ap.add_argument("--output-dir", default=None, help="Directory for auto-named downloads")
    ap.add_argument("--include-source-meta", action="store_true", default=None,
                    help="Also include category, image_url, and product_url in JSON items")
    ap.add_argument("--resume", default=None,
                    help="Existing JSON file to resume from (skips already saved products)")
    ap.add_argument("--browser", action="store_true", default=None,
                    help="Use headless Chromium (Playwright) for JS-rendered / Next.js sites")
    args = ap.parse_args()

    cfg = load_config(args.config)

    url = (args.url or cfg.get("url") or "").strip()
    if not url:
        url = input("Page link: ").strip()
    if not url.startswith("http"):
        sys.exit("Please give a full link starting with http:// or https://")

    pages_raw = args.pages if args.pages is not None else (
        args.max_pages if args.max_pages is not None else cfg.get("pages", "all")
    )
    try:
        start_page, end_page = parse_pages_spec(pages_raw)
    except ValueError as exc:
        sys.exit(str(exc))

    fmt = (args.fmt or cfg.get("format") or "json").strip().lower()
    if fmt not in {"csv", "json", "both"}:
        sys.exit(f"Invalid format {fmt!r}. Choose 'json', 'csv', or 'both'.")

    delay = float(args.delay if args.delay is not None else cfg.get("delay", 1.0))
    batch_size = int(cfg.get("batch_size", 0) or 0)
    batch_pause = float(cfg.get("batch_pause", 60) or 60)
    raw_dir = args.output_dir or cfg.get("output_dir") or DEFAULT_OUTPUT_DIR
    output_dir = raw_dir if os.path.isabs(raw_dir) else os.path.join(BASE_DIR, raw_dir)
    include_meta = (
        args.include_source_meta
        if args.include_source_meta is not None
        else bool(cfg.get("include_source_meta", False))
    )

    out_paths = build_output_paths(url, output_dir, out=args.out, fmt=fmt)

    json_items = []
    skip_count = 0
    if args.resume:
        if not os.path.exists(args.resume):
            sys.exit(f"Resume file not found: {args.resume}")
        with open(args.resume, "r", encoding="utf-8") as rf:
            loaded = json.load(rf)
        if not isinstance(loaded, list):
            sys.exit(f"Invalid resume JSON in {args.resume}: expected a list.")
        json_items = loaded
        skip_count = len(json_items)
        out_paths["json"] = args.resume

    print(f"URL        : {url}")
    print(f"Pages      : {pages_raw} (from {start_page} to {end_page or 'end'})")
    print(f"Format     : {fmt}")
    print(f"Delay      : {delay}s (+jitter)")
    if skip_count:
        print(f"Resuming   : {skip_count} existing products from {args.resume}")
    print(f"Output     : {', '.join(out_paths.values())}")

    global _use_browser
    browser_cfg = args.browser if args.browser is not None else cfg.get("browser", "auto")
    if browser_cfg is True:
        if init_browser():
            _use_browser = True
        else:
            sys.exit("Playwright not installed. Run: pip install playwright && playwright install chromium")

    links = collect_links(url, start_page=start_page, end_page=end_page, delay=delay)
    if not links and browser_cfg == "auto" and not _use_browser:
        print("[info] No links in static HTML — trying headless browser (Playwright) for JS/Next.js site...")
        if init_browser():
            _use_browser = True
            links = collect_links(url, start_page=start_page, end_page=end_page, delay=delay)
        else:
            print("[tip] Playwright is not installed. For JS/Next.js sites, install it with:")
            print("      pip install playwright && playwright install chromium")
    if not links:
        close_browser()
        sys.exit("No product links found on that page.")
    print(f"Found {len(links)} products. Fetching details...")

    csv_file = None
    csv_writer = None
    serial = skip_count

    try:
        if "csv" in out_paths:
            # utf-8-sig so Excel shows Bengali text and the taka sign correctly
            csv_file = open(out_paths["csv"], "w", newline="", encoding="utf-8-sig")
            csv_writer = csv.DictWriter(csv_file, fieldnames=CSV_FIELDS)
            csv_writer.writeheader()

        last_hits = _rate_limit_hits
        fetched_in_batch = 0
        for i, link in enumerate(links, 1):
            if i <= skip_count:
                continue
            data = parse_product(link)
            if _rate_limit_hits > last_hits:
                last_hits = _rate_limit_hits
                if delay < 4.0:
                    delay = 4.0
                    print(f"[info] Auto-increasing delay to {delay}s due to rate limit.")
            if not data:
                print(f"[{i}/{len(links)}] FAILED {link}")
                continue
            serial += 1
            fetched_in_batch += 1

            if csv_writer:
                csv_writer.writerow(format_csv_row(data, serial))
                csv_file.flush()

            if "json" in out_paths:
                json_items.append(format_json_item(data, include_source_meta=include_meta))
                if serial % 5 == 0:
                    save_json_file(out_paths["json"], json_items)

            print(f"[{i}/{len(links)}] {data['title']}")
            if i < len(links):
                if batch_size > 0 and fetched_in_batch % batch_size == 0:
                    print(f"[info] Batch of {batch_size} done. Pausing {int(batch_pause)}s to respect rate limit...")
                    time.sleep(batch_pause)
                else:
                    sleep_with_jitter(delay)
    except KeyboardInterrupt:
        print("\nInterrupted by user. Saving collected products so far...")
    finally:
        close_browser()
        if csv_file:
            csv_file.close()
        if "json" in out_paths and json_items:
            save_json_file(out_paths["json"], json_items)

    print(f"Done. Saved {serial} products -> {', '.join(out_paths.values())}")


if __name__ == "__main__":
    main()
