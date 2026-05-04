import json

import scrapy

from krampouz.items import KrampouzItem


class KawaderstoreSpider(scrapy.Spider):
    name = "kawaderstore"
    allowed_domains = ["kawaderstore.com"]
    custom_settings = {"ROBOTSTXT_OBEY": False}

    def start_requests(self):
        """Generate requests for pages 1-3."""
        for page in range(1, 4):
            url = f"https://kawaderstore.com/en/catalogsearch/result/index/?p={page}&q=KRAMPOUZ"
            yield scrapy.Request(url, callback=self.parse)

    def parse(self, response):
        """Extract product links from search results page."""
        product_links = response.css("a.product-item-link::attr(href)").getall()

        for link in product_links:
            yield response.follow(link, callback=self.parse_product)

    def parse_product(self, response):
        """Extract product details from product page."""
        item = KrampouzItem()

        # Extract from JSON-LD structured data (most reliable for Magento)
        title = ""
        sku = ""
        json_ld = response.xpath('//script[@type="application/ld+json"]/text()').getall()
        for raw_json in json_ld:
            try:
                data = json.loads(raw_json)
                if isinstance(data, dict) and data.get("@type") == "Product":
                    title = data.get("name", "")
                    sku = data.get("sku", "")
                    break
            except (json.JSONDecodeError, TypeError):
                continue

        item["title"] = title.strip() if title else ""
        item["sku"] = sku.strip() if sku else ""
        
        item["url"] = response.url

        # Extract price
        price_text = response.css("span.price::text").get("").strip()
        item["price"] = price_text

        # Extract images from JSON-LD or img tags
        item["images"] = self._extract_images(response)

        # Extract overview and specs
        item["overview"], item["specs"] = self._extract_description_groups(response)

        item["source_page"] = response.url

        yield item

    def _extract_images(self, response):
        """Extract product images from the page."""
        image_urls = []

        # Try to extract from JSON-LD structured data first
        json_ld = response.xpath('//script[@type="application/ld+json"]/text()').getall()
        for raw_json in json_ld:
            try:
                data = json.loads(raw_json)
                if isinstance(data, dict) and data.get("@type") == "Product":
                    img = data.get("image")
                    if img:
                        if isinstance(img, str):
                            image_urls.append(img)
                        elif isinstance(img, list):
                            image_urls.extend(img)
                    break
            except (json.JSONDecodeError, TypeError):
                continue

        # Fallback: extract from img tags
        if not image_urls:
            img_tags = response.css("img.gallery-placeholder__image::attr(src)").getall()
            if not img_tags:
                img_tags = response.css("img.product-image-photo::attr(src)").getall()
            image_urls.extend(img_tags)

        # Normalize and deduplicate
        normalized_urls = []
        seen = set()
        for url in image_urls:
            if not url:
                continue
            absolute_url = response.urljoin(url)
            if absolute_url not in seen:
                seen.add(absolute_url)
                normalized_urls.append(absolute_url)

        return normalized_urls

    def _extract_description_groups(self, response):
        """Extract overview and specs from product description."""
        overview = []
        specs = []

        # Extract short description (overview)
        short_desc = response.css("p.short-description::text").get("").strip()
        if short_desc:
            overview.append(short_desc)

        # Extract meta description as fallback overview
        meta_desc = response.xpath("//meta[@name='description']/@content").get("").strip()
        if meta_desc and meta_desc not in overview:
            overview.append(meta_desc)

        # Try to extract specifications from structured formats
        # Magento typically uses tables for specs
        spec_rows = response.xpath(
            "//table[contains(@class, 'data-table') or contains(@class, 'specs')]//tr"
        )
        for row in spec_rows:
            cols = row.xpath(".//td/text()").getall()
            spec_text = " - ".join([c.strip() for c in cols if c.strip()])
            if spec_text and len(spec_text) > 5:
                specs.append(spec_text)

        # Alternative: Try definition lists
        if not specs:
            spec_pairs = response.xpath(
                "//dl[contains(@class, 'specs') or contains(@class, 'attributes')]"
            )
            for dl in spec_pairs:
                pairs = dl.xpath(".//dt/text() | .//dd/text()")
                pairs_text = [p.strip() for p in pairs.getall() if p.strip()]
                if pairs_text:
                    specs.append(" ".join(pairs_text[:2]))

        return overview, specs
