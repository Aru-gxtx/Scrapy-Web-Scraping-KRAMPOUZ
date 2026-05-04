import json
import scrapy
from scrapy.http import TextResponse

from krampouz.items import KrampouzItem


class KrampouzComSpider(scrapy.Spider):
    name = "krampouz.com"
    allowed_domains = ["krampouz.com", "www.krampouz.com"]
    start_urls = ["https://www.krampouz.com/en/"]
    custom_settings = {"ROBOTSTXT_OBEY": False}

    def parse(self, response):
        """Discover product pages from the homepage / category pages.

        Strategy:
        - follow any links that match /en/product/ (product pages)
        - follow category / pagination links that contain '/en/' but are not product pages or account pages
        """
        # product links: /en/product/... (clean URLs without .html)
        product_href_re = r"(?:/en/product/[^\s'\"?]+/?|https?://(?:www\.)?krampouz\.com/en/product/[^\s'\"?]+/?)"
        for href in set(response.css("a::attr(href)").re(product_href_re)):
            # clean up URL by removing query strings and fragments
            href = href.split('?')[0].split('#')[0]
            yield response.follow(href, callback=self.parse_product)

        # also follow category / pagination links that stay on /en/ but skip account/cart/checkout
        skip_patterns = ['my-account', 'lost-password', 'account-creation', 'cart', 'checkout', 'product']
        for href in response.css("a::attr(href)").getall():
            if href and "/en/" in href:
                if not any(p in href for p in skip_patterns):
                    yield response.follow(href, callback=self.parse)

    def parse_product(self, response: TextResponse):
        """Extract product details and group them into images / overview / specs.

        Preference order / fallbacks:
        - JSON-LD Product structured data (name, sku, image, description)
        - meta tags (og:title, meta description)
        - DOM selectors (h1, p.short-description, tables) as last resort
        """
        item = KrampouzItem()

        # --- JSON-LD extraction (preferred) ---
        title = ""
        sku = ""
        images = []
        json_ld_scripts = response.xpath("//script[@type='application/ld+json']/text()").getall()
        for raw in json_ld_scripts:
            try:
                data = json.loads(raw)
            except Exception:
                continue

            # handle the common case where a single Product object exists
            if isinstance(data, dict) and data.get("@type") == "Product":
                title = data.get("name", title) or title
                sku = data.get("sku", sku) or sku
                img = data.get("image")
                if img:
                    if isinstance(img, str):
                        images.append(img)
                    elif isinstance(img, (list, tuple)):
                        images.extend(img)
                # description may be available in JSON-LD
                break

            # sometimes the script contains a list with Product inside
            if isinstance(data, (list, tuple)):
                for entry in data:
                    if isinstance(entry, dict) and entry.get("@type") == "Product":
                        title = entry.get("name", title) or title
                        sku = entry.get("sku", sku) or sku
                        img = entry.get("image")
                        if img:
                            if isinstance(img, str):
                                images.append(img)
                            elif isinstance(img, (list, tuple)):
                                images.extend(img)
                        break

        # --- Fallbacks for title/sku ---
        if not title:
            title = response.xpath("//meta[@property='og:title']/@content").get() or response.css("h1::text").get() or ""
        if not sku:
            sku = response.xpath("//script[contains(., 'sku')]/text()").re_first(r'"sku"\s*[:"]+\s*"?([A-Za-z0-9_-]+)') or ""

        item["title"] = title.strip() if title else ""
        item["sku"] = sku.strip() if sku else ""
        item["url"] = response.url

        # --- Price ---
        price = response.css("span.price::text").get() or response.xpath("//meta[@property='product:price:amount']/@content").get() or ""
        item["price"] = price.strip()

        # --- Images: JSON-LD first, then DOM fallbacks ---
        if not images:
            # try og:image
            og = response.xpath("//meta[@property='og:image']/@content").get()
            if og:
                images.append(og)
        if not images:
            # take product images (restrict common media paths and extensions)
            img_candidates = response.css("img::attr(src), img::attr(data-src)").getall()
            for u in img_candidates:
                if not u:
                    continue
                if any(x in u for x in ["/media/", "/uploads/", "/wp-content/"]) or u.lower().endswith(('.jpg', '.jpeg', '.png', '.webp')):
                    images.append(u)

        # normalize and deduplicate images
        normalized = []
        seen = set()
        for u in images:
            if not u:
                continue
            abs_u = response.urljoin(u)
            if abs_u not in seen:
                seen.add(abs_u)
                normalized.append(abs_u)
        item["images"] = normalized

        # --- Overview and specs grouping ---
        overview = []
        specs = []

        # overview: meta description, short description, JSON-LD description
        meta_desc = response.xpath("//meta[@name='description']/@content").get()
        if meta_desc:
            overview.append(meta_desc.strip())

        short_desc = response.css("p.short-description::text, div.short-description::text, div.product-short-description::text").getall()
        overview.extend([s.strip() for s in short_desc if s and s.strip()])

        # JSON-LD description
        for raw in json_ld_scripts:
            try:
                data = json.loads(raw)
            except Exception:
                continue
            if isinstance(data, dict) and data.get("@type") == "Product":
                desc = data.get("description")
                if desc:
                    overview.append(desc.strip())
                    break
            if isinstance(data, (list, tuple)):
                for entry in data:
                    if isinstance(entry, dict) and entry.get("@type") == "Product":
                        desc = entry.get("description")
                        if desc:
                            overview.append(desc.strip())
                            break

        # specs: look for tables, dl, or any lines with key: value
        # table rows
        rows = response.xpath("//table[contains(@class,'spec') or contains(@class,'data-table')]//tr")
        for r in rows:
            k = " ".join([t.strip() for t in r.xpath('.//th//text() | .//td[1]//text()').getall() if t.strip()])
            v = " ".join([t.strip() for t in r.xpath('.//td[2]//text()').getall() if t.strip()])
            if k and v:
                specs.append(f"{k}: {v}")

        # definition lists
        if not specs:
            dls = response.xpath("//dl[contains(@class,'spec') or contains(@class,'attribute')]")
            for dl in dls:
                dts = dl.xpath('.//dt/text()').getall()
                dds = dl.xpath('.//dd/text()').getall()
                for a, b in zip(dts, dds):
                    a = a.strip(); b = b.strip()
                    if a and b:
                        specs.append(f"{a}: {b}")

        # fallback: find any visible text lines that contain colon and look like specs
        if not specs:
            cand = response.xpath("//div[contains(@class,'product') or contains(@class,'description')]//text() | //body//text()").getall()
            for line in cand:
                t = line.strip()
                if not t or len(t) > 200:
                    continue
                if ":" in t and any(ch.isalpha() for ch in t):
                    specs.append(t)

        # clean up overview / specs
        overview = [o for o in overview if o and len(o) > 0][:6]
        specs = [s for s in specs if s and len(s) > 3][:40]

        item["overview"] = overview
        item["specs"] = specs
        item["source_page"] = response.url

        yield item
