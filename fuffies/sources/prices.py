"""What coins cost in euros: from Kraken, and from CoinGecko if Kraken does not know or is not responding.

Only the names of coins go out, never how many there are. Only coins of the list
below are asked for: a share can have the same short name as some coin, and a
wrong price is worse than none. Shares and funds are left out, as every free
source either wants a key or does not allow programs.
"""

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx

from . import Failed, Found, Price, Source

KRAKEN = "https://api.kraken.com/0/public/OHLC"
COINGECKO = "https://api.coingecko.com/api/v3/coins"
RENAMED = {"BTC": "XBT", "DOGE": "XDG"}  # Kraken's own names
COINS = {  # CoinGecko's names
    "BTC": "bitcoin", "XMR": "monero", "ETH": "ethereum", "EURC": "euro-coin", "USDC": "usd-coin", "USDT": "tether",
    "DAI": "dai", "LTC": "litecoin", "BCH": "bitcoin-cash", "XRP": "ripple", "ADA": "cardano", "SOL": "solana",
    "DOT": "polkadot", "DOGE": "dogecoin", "XLM": "stellar", "ATOM": "cosmos", "XTZ": "tezos", "ALGO": "algorand",
    "LINK": "chainlink", "UNI": "uniswap", "AAVE": "aave", "AVAX": "avalanche-2", "TRX": "tron", "NEAR": "near",
    "FIL": "filecoin", "ZEC": "zcash", "DASH": "dash", "ETC": "ethereum-classic", "BNB": "binancecoin",
    "TON": "the-open-network", "POL": "polygon-ecosystem-token", "ARB": "arbitrum", "OP": "optimism", "SUI": "sui",
    "APT": "aptos", "HBAR": "hedera-hashgraph", "ICP": "internet-computer", "KAS": "kaspa", "SHIB": "shiba-inu",
    "PEPE": "pepe", "WBTC": "wrapped-bitcoin", "STETH": "staked-ether",
}
SPELLED = {  # where CoinGecko's name does not read well
    "XRP": "XRP", "USDC": "USD Coin", "AVAX": "Avalanche", "BNB": "BNB", "POL": "Polygon", "TON": "Toncoin",
    "TRX": "TRON", "NEAR": "NEAR", "HBAR": "Hedera", "STETH": "Staked Ether",
}
DRAWN = {  # coins with a picture in web/icons/coins
    "BTC", "XMR", "ETH", "USDC", "USDT", "DAI", "LTC", "BCH", "XRP", "ADA", "SOL", "DOT", "DOGE", "XLM", "ATOM", "XTZ",
    "ALGO", "LINK", "UNI", "AAVE", "AVAX", "TRX", "FIL", "ZEC", "DASH", "ETC", "BNB", "ICP", "WBTC", "POL",
}
DAYS = 700  # Kraken gives 720 candles, CoinGecko 365 days


def coin_name(coin):
    """BTC: Bitcoin. None if it is no coin of the list."""
    return SPELLED.get(coin) or (COINS[coin].replace("-", " ").title() if coin in COINS else None)


PICTURES = {name.lower(): f"/s/-/icons/coins/{coin.lower()}.svg" for coin in DRAWN for name in (coin, coin_name(coin))}


def coin_picture(name):
    """The address of a coin's picture, by its name or short name. None if there is none."""
    return PICTURES.get((name or "").lower())


def _day(seconds):
    return datetime.fromtimestamp(seconds, UTC).date()


class Prices(Source):
    kind = "prices"
    title = "Crypto prices"
    about = "Prices in euros from Kraken and CoinGecko. They only see which coins you ask for, not your balances."
    every = 60
    fields = ()
    transport = None  # tests put theirs here

    def fetch(self, since, answer=None):
        found, memory, broken = Found(), self.memory.setdefault("coins", {}), []
        coins = [c for c in dict.fromkeys(self.config.get("currencies") or []) if c in COINS]
        with httpx.Client(transport=self.transport, timeout=30) as self.client:
            for coin in coins:
                known = memory.get(coin)  # [asked back to, last day there]
                # As far back as the coin was held, so that its history is complete.
                back = min(since, date.fromisoformat((self.config.get("first") or {}).get(coin) or since.isoformat()))
                start = back
                if known and known[0] <= back.isoformat():
                    start = max(back, date.fromisoformat(known[1]))  # that day was not over yet
                prices = self._kraken(coin, start) or self._coingecko(coin, start)
                if not prices:
                    broken.append(coin)
                    continue
                found.prices += [Price(coin, price, day) for day, price in sorted(prices.items())]
                asked = min(back.isoformat(), known[0]) if known else back.isoformat()
                memory[coin] = [asked, max(prices).isoformat()]
        if broken and len(broken) == len(coins):
            raise Failed("Kraken and CoinGecko are not returning prices right now.")
        if broken:
            found.note = f"No current price for {', '.join(broken)}."
        return found

    def _get(self, url, **params):
        """The answer, or None if there is none: the other source may have one."""
        try:
            answer = self.client.get(url, params=params)
            return json.loads(answer.text, parse_float=Decimal) if answer.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None

    def _kraken(self, coin, start):
        def candles(minutes, after):
            data = self._get(KRAKEN, pair=f"{RENAMED.get(coin, coin)}EUR", interval=minutes, since=after) or {}
            if data.get("error"):
                return []
            return next((v for k, v in (data.get("result") or {}).items() if k != "last"), [])

        first = int(datetime(start.year, start.month, start.day, tzinfo=UTC).timestamp()) - 1
        daily = {_day(c[0]): Decimal(c[4]) for c in candles(1440, first)}
        out = {day: price for day, price in daily.items() if day >= start}
        if daily and start < min(daily) and (datetime.now(UTC).date() - start).days > DAYS:
            for c in candles(10080, first - 7 * 86400):  # further back only by the week; it closes on its last day
                day = _day(c[0]) + timedelta(days=6)
                if start <= day < min(daily):
                    out[day] = Decimal(c[4])
        return out

    def _coingecko(self, coin, start):
        days = min(365, (datetime.now(UTC).date() - start).days + 1)
        data = self._get(f"{COINGECKO}/{COINS[coin]}/market_chart", vs_currency="eur", days=days, interval="daily")
        # A price at midnight is the last one of the day before, as with Kraken.
        prices = {_day(at / 1000 - 3600): round(Decimal(price), 8) for at, price in (data or {}).get("prices") or []}
        return {day: price for day, price in prices.items() if day >= start}
