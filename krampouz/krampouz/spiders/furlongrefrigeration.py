import re

import scrapy

from krampouz.items import KrampouzItem


class FurlongrefrigerationSpider(scrapy.Spider):
    name = "furlongrefrigeration"
    allowed_domains = ["www.furlongrefrigeration.com"]
    start_urls = [
        "https://www.furlongrefrigeration.com/online-catalogue-all-products/manufacturer/krampouz/by,mf_name/dirDesc.html",
        "https://www.furlongrefrigeration.com/online-catalogue-all-products/manufacturer/krampouz/by,mf_name/dirDesc/results,61-120.html",
        "https://www.furlongrefrigeration.com/online-catalogue-all-products/manufacturer/krampouz/by,mf_name/dirDesc/results,121-180.html",
    ]

    def parse(self, response):
        """Collect product links from the manufacturer listing pages."""
        product_links = response.css(
            "a[href*='detail.html']::attr(href), a.uk-button-primary::attr(href)"
        ).getall()

        for href in dict.fromkeys(product_links):
            if href and "task=askquestion" not in href:
                yield response.follow(href, callback=self.parse_product)

    def parse_product(self, response):
        """Extract the product page into images, overview, and specs groups."""
        item = KrampouzItem()

        title = response.css(".productdetails h1::text, h1::text").get() or ""

        short_description = " ".join(
            text.strip()
            for text in response.css(".product-short-description ::text").getall()
            if text and text.strip()
        )

        model_no = ""
        if short_description:
            match = re.search(r"Model No:\s*([^\s<]+)", short_description, flags=re.I)
            if match:
                model_no = match.group(1).strip()

        if not model_no:
            model_no = (
                response.xpath("normalize-space(//input[@name='pname']/@value)").get()
                or response.xpath("normalize-space(//input[@name='virtuemart_product_id[]']/@value)").get()
                or ""
            )

        images = []
        main_image = response.css(".main-image a::attr(href), .main-image img::attr(src)").get()
        if main_image:
            images.append(main_image)

        for href in response.css("a[rel='vm-additional-images']::attr(href)").getall():
            if href:
                images.append(href)

        normalized_images = []
        seen_images = set()
        for href in images:
            absolute_href = response.urljoin(href)
            if absolute_href not in seen_images:
                seen_images.add(absolute_href)
                normalized_images.append(absolute_href)

        overview = []
        if title:
            overview.append(title.strip())
        if short_description:
            overview.append(short_description.strip())

        description_nodes = response.css(".product-description")
        description_text = []
        if description_nodes:
            for line in description_nodes.xpath(".//text() | .//br").getall():
                text = line.strip()
                if text:
                    description_text.append(text)

        specs = []
        for line in description_text:
            cleaned = re.sub(r"\s+", " ", line).strip()
            if not cleaned:
                continue
            if cleaned.lower() == "description":
                continue
            if cleaned not in specs:
                specs.append(cleaned)

        item["title"] = title.strip()
        item["url"] = response.url
        item["sku"] = model_no.strip()
        item["price"] = ""
        item["images"] = normalized_images
        item["overview"] = overview
        item["specs"] = specs
        item["source_page"] = response.url

        yield item
