from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from threading import Lock
from urllib.parse import quote_plus

import requests

from app.models import Bar, NewsItem, Quote
from app.settings import settings


class MarketDataProvider:
    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "TradingAlgorithmAgent/0.1"})
        self.lock = Lock()
        self.quote_cache: dict[str, tuple[float, Quote]] = {}
        self.history_cache: dict[tuple[str, str, str], tuple[float, list[Bar]]] = {}

    def get_quote(self, symbol: str) -> Quote:
        symbol = symbol.upper()
        cached = self._get_cached_quote(symbol)
        if cached is not None:
            return cached
        for getter in (self._finnhub_quote, self._alpha_vantage_quote, self._yahoo_quote):
            quote = getter(symbol)
            if quote is not None:
                self._set_cached_quote(symbol, quote)
                return quote
        raise RuntimeError(f"No quote provider returned data for {symbol}.")

    def get_history(self, symbol: str) -> list[Bar]:
        symbol = symbol.upper()
        for getter in (self._alpha_vantage_history, self._yahoo_history):
            bars = getter(symbol)
            if bars:
                return bars
        return []

    def get_intraday_history(self, symbol: str, range_value: str = "1d", interval: str = "1m") -> list[Bar]:
        symbol = symbol.upper()
        allowed_ranges = {"1d", "5d", "1mo", "3mo", "6mo", "1y"}
        allowed_intervals = {"1m", "2m", "5m", "15m", "30m", "60m", "1d"}
        if range_value not in allowed_ranges:
            range_value = "1d"
        if interval not in allowed_intervals:
            interval = "1m"
        cache_key = (symbol, range_value, interval)
        cached = self._get_cached_history(cache_key)
        if cached is not None:
            return cached
        data = self._get_json(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{quote_plus(symbol)}",
            {"range": range_value, "interval": interval},
        )
        result = (((data or {}).get("chart") or {}).get("result") or [])
        if not result:
            return []
        timestamps = result[0].get("timestamp") or []
        closes = (((result[0].get("indicators") or {}).get("quote") or [{}])[0].get("close") or [])
        bars = []
        for stamp, close in zip(timestamps, closes):
            if close is None:
                continue
            bars.append(Bar(timestamp=datetime.fromtimestamp(stamp, UTC).isoformat(), close=float(close)))
        bars = bars[-390:]
        self._set_cached_history(cache_key, bars)
        return bars

    def _get_cached_quote(self, symbol: str) -> Quote | None:
        with self.lock:
            cached = self.quote_cache.get(symbol)
        if not cached:
            return None
        timestamp, quote = cached
        if time.monotonic() - timestamp <= 2.5:
            return quote
        return None

    def _set_cached_quote(self, symbol: str, quote: Quote) -> None:
        with self.lock:
            self.quote_cache[symbol] = (time.monotonic(), quote)

    def _get_cached_history(self, cache_key: tuple[str, str, str]) -> list[Bar] | None:
        with self.lock:
            cached = self.history_cache.get(cache_key)
        if not cached:
            return None
        timestamp, bars = cached
        if time.monotonic() - timestamp <= 20:
            return bars
        return None

    def _set_cached_history(self, cache_key: tuple[str, str, str], bars: list[Bar]) -> None:
        with self.lock:
            self.history_cache[cache_key] = (time.monotonic(), bars)

    def _finnhub_quote(self, symbol: str) -> Quote | None:
        if not settings.finnhub_api_key:
            return None
        url = "https://finnhub.io/api/v1/quote"
        data = self._get_json(url, {"symbol": symbol, "token": settings.finnhub_api_key})
        if not data or not data.get("c"):
            return None
        previous_close = float(data.get("pc") or 0) or None
        price = float(data["c"])
        change_percent = ((price / previous_close) - 1) * 100 if previous_close else 0.0
        return Quote(
            symbol=symbol,
            price=price,
            previous_close=previous_close,
            change_percent=change_percent,
            provider="Finnhub",
            timestamp=datetime.now(UTC).isoformat(),
        )

    def _alpha_vantage_quote(self, symbol: str) -> Quote | None:
        if not settings.alpha_vantage_api_key:
            return None
        data = self._get_json(
            "https://www.alphavantage.co/query",
            {
                "function": "GLOBAL_QUOTE",
                "symbol": symbol,
                "apikey": settings.alpha_vantage_api_key,
            },
        )
        quote = (data or {}).get("Global Quote") or {}
        price = quote.get("05. price")
        if not price:
            return None
        previous_close = float(quote.get("08. previous close") or 0) or None
        raw_change = quote.get("10. change percent", "0%").replace("%", "")
        return Quote(
            symbol=symbol,
            price=float(price),
            previous_close=previous_close,
            change_percent=float(raw_change or 0),
            provider="Alpha Vantage",
            timestamp=datetime.now(UTC).isoformat(),
        )

    def _yahoo_quote(self, symbol: str) -> Quote | None:
        data = self._get_json(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{quote_plus(symbol)}",
            {"range": "1d", "interval": "1m"},
        )
        result = (((data or {}).get("chart") or {}).get("result") or [])
        if not result:
            return None
        meta = result[0].get("meta") or {}
        price = meta.get("regularMarketPrice") or meta.get("previousClose")
        if not price:
            return None
        previous_close = meta.get("previousClose")
        change_percent = ((float(price) / float(previous_close)) - 1) * 100 if previous_close else 0.0
        return Quote(
            symbol=symbol,
            price=float(price),
            previous_close=previous_close,
            change_percent=change_percent,
            provider="Yahoo Finance chart",
            timestamp=datetime.now(UTC).isoformat(),
        )

    def _alpha_vantage_history(self, symbol: str) -> list[Bar]:
        if not settings.alpha_vantage_api_key:
            return []
        data = self._get_json(
            "https://www.alphavantage.co/query",
            {
                "function": "TIME_SERIES_DAILY",
                "symbol": symbol,
                "outputsize": "compact",
                "apikey": settings.alpha_vantage_api_key,
            },
        )
        series = (data or {}).get("Time Series (Daily)") or {}
        bars = [
            Bar(timestamp=day, close=float(values["4. close"]))
            for day, values in sorted(series.items())
            if values.get("4. close")
        ]
        return bars[-120:]

    def _yahoo_history(self, symbol: str) -> list[Bar]:
        data = self._get_json(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{quote_plus(symbol)}",
            {"range": "6mo", "interval": "1d"},
        )
        result = (((data or {}).get("chart") or {}).get("result") or [])
        if not result:
            return []
        timestamps = result[0].get("timestamp") or []
        closes = (((result[0].get("indicators") or {}).get("quote") or [{}])[0].get("close") or [])
        bars = []
        for stamp, close in zip(timestamps, closes):
            if close is None:
                continue
            bars.append(Bar(timestamp=datetime.fromtimestamp(stamp, UTC).date().isoformat(), close=float(close)))
        return bars[-120:]

    def _get_json(self, url: str, params: dict[str, str] | None = None) -> dict | None:
        try:
            response = self.session.get(url, params=params, timeout=settings.request_timeout)
            response.raise_for_status()
            return response.json()
        except requests.RequestException:
            return None
        except ValueError:
            return None


class NewsProvider:
    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "TradingAlgorithmAgent/0.1"})

    def get_news(self, symbol: str) -> list[NewsItem]:
        symbol = symbol.upper()
        for getter in (self._newsapi_news, self._finnhub_news, self._yahoo_rss_news):
            items = getter(symbol)
            if items:
                return items[:10]
        return []

    def _newsapi_news(self, symbol: str) -> list[NewsItem]:
        if not settings.news_api_key:
            return []
        data = self._get_json(
            "https://newsapi.org/v2/everything",
            {
                "q": f"{symbol} stock OR market",
                "language": "en",
                "sortBy": "publishedAt",
                "pageSize": "10",
                "apiKey": settings.news_api_key,
            },
        )
        articles = (data or {}).get("articles") or []
        return [
            NewsItem(
                title=article.get("title") or "",
                source=(article.get("source") or {}).get("name") or "NewsAPI",
                url=article.get("url"),
                published_at=article.get("publishedAt"),
            )
            for article in articles
            if article.get("title")
        ]

    def _finnhub_news(self, symbol: str) -> list[NewsItem]:
        if not settings.finnhub_api_key:
            return []
        today = datetime.now(UTC).date()
        start = today - timedelta(days=7)
        data = self._get_json(
            "https://finnhub.io/api/v1/company-news",
            {
                "symbol": symbol,
                "from": start.isoformat(),
                "to": today.isoformat(),
                "token": settings.finnhub_api_key,
            },
        )
        if not isinstance(data, list):
            return []
        return [
            NewsItem(
                title=item.get("headline") or "",
                source=item.get("source") or "Finnhub",
                url=item.get("url"),
                published_at=datetime.fromtimestamp(item.get("datetime", time.time()), UTC).isoformat(),
            )
            for item in data[:10]
            if item.get("headline")
        ]

    def _yahoo_rss_news(self, symbol: str) -> list[NewsItem]:
        url = f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={quote_plus(symbol)}&region=US&lang=en-US"
        try:
            response = self.session.get(url, timeout=settings.request_timeout)
            response.raise_for_status()
            root = ET.fromstring(response.content)
        except (requests.RequestException, ET.ParseError):
            return []
        items = []
        for item in root.findall(".//item")[:10]:
            title = (item.findtext("title") or "").strip()
            if not title:
                continue
            items.append(
                NewsItem(
                    title=title,
                    source="Yahoo Finance RSS",
                    url=item.findtext("link"),
                    published_at=item.findtext("pubDate"),
                )
            )
        return items

    def _get_json(self, url: str, params: dict[str, str] | None = None) -> dict | list | None:
        try:
            response = self.session.get(url, params=params, timeout=settings.request_timeout)
            response.raise_for_status()
            return response.json()
        except requests.RequestException:
            return None
        except ValueError:
            return None
