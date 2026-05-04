# Define here the models for your scraped items
#
# See documentation in:
# https://docs.scrapy.org/en/latest/topics/items.html

import scrapy


class KrampouzItem(scrapy.Item):
    title = scrapy.Field()
    url = scrapy.Field()
    sku = scrapy.Field()
    price = scrapy.Field()
    images = scrapy.Field()
    overview = scrapy.Field()
    specs = scrapy.Field()
    source_page = scrapy.Field()
