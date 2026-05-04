import json

import scrapy

from krampouz.items import KrampouzItem


class PancakekingSpider(scrapy.Spider):
    name = "pancakeking"
    allowed_domains = ["www.pancakeking.ie"]
    custom_settings = {"ROBOTSTXT_OBEY": False}
    start_urls = ["https://www.pancakeking.ie/search?options%5Bprefix%5D=last&page=1&q=Krampouz&type=product%2Carticle%1Cpage"]

    def parse(self, response):
        product_links = response.css(
            "div.product-block a.title::attr(href), div.product-block .image a::attr(href)"
        ).getall()

        for href in dict.fromkeys(product_links):
            yield response.follow(href, callback=self.parse_product)

        next_page = response.css(
            "div.results-pagination a.next::attr(href), "
            "div.results-pagination a[rel='next']::attr(href), "
            "div.results-pagination a[aria-label='Next']::attr(href), "
            "div.results-pagination a[title='Next']::attr(href), "
            "ul.pagination a.next::attr(href), "
            "ul.pagination a[rel='next']::attr(href)"
        ).get()

        if next_page:
            yield response.follow(next_page, callback=self.parse)

    def parse_product(self, response):
        item = KrampouzItem()
        item["title"] = self._first_text(
            response.css("h1.product-title::text, meta[property='og:title']::attr(content)")
        )
        item["url"] = response.url
        item["sku"] = self._first_text(response.css(".sku__value::text"))
        item["price"] = self._first_text(
            response.css(".current-price::text, meta[property='og:price:amount']::attr(content)")
        )
        item["images"] = self._extract_images(response)
        item["overview"], item["specs"] = self._extract_description_groups(response)
        item["source_page"] = response.css("meta[property='og:url']::attr(content)").get() or response.url

        yield item

    def _first_text(self, selector):
        value = selector.get()
        return value.strip() if isinstance(value, str) and value.strip() else None

    def _extract_images(self, response):
        image_urls = []
        found_json_images = False

        for raw_json in response.css("script[type='application/json'][id^='ccProductJson-']::text").getall():
            try:
                data = json.loads(raw_json)
            except json.JSONDecodeError:
                continue

            for image_url in data.get("images", []) or []:
                image_urls.append(image_url)
                found_json_images = True

            for media in data.get("media", []) or []:
                preview_image = media.get("preview_image") or {}
                if media.get("src"):
                    image_urls.append(media["src"])
                    found_json_images = True
                if preview_image.get("src"):
                    image_urls.append(preview_image["src"])
                    found_json_images = True

            featured_image = data.get("featured_image")
            if featured_image:
                image_urls.append(featured_image)
                found_json_images = True

        if not found_json_images:
            image_urls.extend(
                response.css(
                    "img.rimage__image::attr(data-lazy-src), img.rimage__image::attr(src), .product-details img::attr(src)"
                ).getall()
            )

        normalized_urls = []
        seen = set()
        for image_url in image_urls:
            if not image_url:
                continue
            absolute_url = response.urljoin(image_url)
            absolute_url = absolute_url.replace("_{width}x", "_1024x1024")
            if absolute_url in seen:
                continue
            seen.add(absolute_url)
            normalized_urls.append(absolute_url)

        return normalized_urls

    def _extract_description_groups(self, response):
        overview = []
        specs = []
        description = response.css("div.product-description")

        if not description:
            return overview, specs

        current_group = None

        for element in description.xpath("./*"):
            tag_name = (element.root.tag or "").lower()
            text = element.xpath("normalize-space(.)").get()

            if not text:
                continue

            if tag_name in {"h1", "h2", "h3", "h4", "h5", "h6", "strong", "b"}:
                heading = text.lower()
                if any(keyword in heading for keyword in ("spec", "technical", "details")):
                    current_group = "specs"
                elif any(keyword in heading for keyword in ("overview", "description", "about", "summary")):
                    current_group = "overview"
                continue

            if tag_name in {"ul", "ol"}:
                list_items = [li.xpath("normalize-space(.)").get() for li in element.xpath("./li")]
                list_items = [item for item in list_items if item]
                if current_group == "overview":
                    overview.extend(list_items)
                else:
                    specs.extend(list_items)
                continue

            if current_group == "specs":
                specs.append(text)
            else:
                overview.append(text)

        return overview, specs
