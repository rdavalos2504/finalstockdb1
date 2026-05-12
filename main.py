"""
main.py — Stock Price Research API
====================================
FastAPI + SQLModel application for stock price research.
Serves a frontend from /static and exposes a REST API for stock data.

Routes (all touch the database):
  GET  /stocks              — list all tickers in the DB
  GET  /stocks/{ticker}     — get full price history for a ticker
  POST /stocks/fetch        — fetch & store latest prices from Yahoo Finance
  GET  /stocks/{ticker}/latest  — get the most recent price bar
  GET  /stocks/{ticker}/summary — get summary stats for a ticker

Run with:
  uvicorn main:app --reload
"""

from __future__ import annotations

import os
from datetime import date, datetime
from typing import List, Optional

import yfinance as yf
import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlmodel import Field, Session, SQLModel, create_engine, select


# ── Database setup ────────────────────────────────────────────────────────────
DATABASE_URL = "sqlite:///stocks.db"
engine = create_engine(DATABASE_URL, echo=False,
                       connect_args={"check_same_thread": False})


# ── SQLModel table ────────────────────────────────────────────────────────────
class StockPrice(SQLModel, table=True):
    __tablename__ = "stock_prices"

    id:     Optional[int] = Field(default=None, primary_key=True)
    date:   str           = Field(index=True)
    open:   float
    high:   float
    low:    float
    close:  float
    volume: int
    ticker: str           = Field(index=True)


# ── Pydantic response models ──────────────────────────────────────────────────
class StockPriceRead(SQLModel):
    id:     Optional[int]
    date:   str
    open:   float
    high:   float
    low:    float
    close:  float
    volume: int
    ticker: str


class FetchRequest(SQLModel):
    tickers:    List[str]
    start_date: str = "2020-01-01"


class SummaryResponse(SQLModel):
    ticker:       str
    total_bars:   int
    first_date:   str
    last_date:    str
    latest_close: float
    high_52w:     float
    low_52w:      float
    avg_volume:   int


class TickerList(SQLModel):
    tickers: List[str]
    count:   int


# ── Create tables ─────────────────────────────────────────────────────────────
SQLModel.metadata.create_all(engine)

# ── App ───────────────────────────────────────────────────────────────────────
app = FastAPI(
    title="Stock Price Research API",
    description="FastAPI + SQLModel application for stock research. "
                "Fetches, stores, and serves historical stock price data.",
    version="1.0.0",
)

# Serve static frontend
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/", include_in_schema=False)
def root():
    """Serve the frontend."""
    return FileResponse("static/index.html")


# ── Route 1: List all tickers ─────────────────────────────────────────────────
@app.get("/stocks", response_model=TickerList, tags=["Stocks"])
def list_tickers():
    """
    Return every unique ticker symbol stored in the database.
    Touches DB: SELECT DISTINCT ticker FROM stock_prices.
    """
    with Session(engine) as session:
        results = session.exec(select(StockPrice.ticker).distinct()).all()
        tickers = sorted(set(results))
    return TickerList(tickers=tickers, count=len(tickers))


# ── Route 2: Get price history for a ticker ───────────────────────────────────
@app.get("/stocks/{ticker}", response_model=List[StockPriceRead], tags=["Stocks"])
def get_stock_history(
    ticker: str,
    limit:  int = Query(default=252, ge=1, le=5000,
                        description="Number of most recent bars to return"),
):
    """
    Return historical OHLCV data for the given ticker.
    Touches DB: SELECT * FROM stock_prices WHERE ticker = ? ORDER BY date DESC LIMIT ?.
    """
    ticker = ticker.upper()
    with Session(engine) as session:
        statement = (
            select(StockPrice)
            .where(StockPrice.ticker == ticker)
            .order_by(StockPrice.date.desc())
            .limit(limit)
        )
        rows = session.exec(statement).all()

    if not rows:
        raise HTTPException(
            status_code=404,
            detail=f"No data found for ticker '{ticker}'. "
                   f"Use POST /stocks/fetch to load it first."
        )
    return rows


# ── Route 3: Fetch & store prices from Yahoo Finance ─────────────────────────
@app.post("/stocks/fetch", tags=["Stocks"])
def fetch_and_store(request: FetchRequest):
    """
    Download historical prices from Yahoo Finance and store them in the DB.
    Touches DB: INSERT OR IGNORE into stock_prices for each ticker.
    Returns a summary of rows inserted per ticker.
    """
    results  = {}
    required = {"Open", "High", "Low", "Close", "Volume"}

    with Session(engine) as session:
        for sym in request.tickers:
            sym = sym.upper().strip()
            try:
                raw = yf.download(
                    sym,
                    start=request.start_date,
                    auto_adjust=True,
                    progress=False,
                )
                if raw is None or raw.empty:
                    results[sym] = {"status": "skipped", "reason": "no data returned"}
                    continue

                if isinstance(raw.columns, pd.MultiIndex):
                    raw.columns = raw.columns.get_level_values(0)

                missing = required - set(raw.columns)
                if missing:
                    results[sym] = {"status": "skipped",
                                    "reason": f"missing columns: {missing}"}
                    continue

                raw.index.name = "Date"
                raw.reset_index(inplace=True)
                raw["Date"] = pd.to_datetime(raw["Date"]).dt.strftime("%Y-%m-%d")
                raw.dropna(subset=["Open", "High", "Low", "Close"], inplace=True)

                inserted = 0
                for _, row in raw.iterrows():
                    # Check for existing row (manual UNIQUE enforcement)
                    existing = session.exec(
                        select(StockPrice)
                        .where(StockPrice.ticker == sym)
                        .where(StockPrice.date   == str(row["Date"]))
                    ).first()
                    if existing:
                        continue

                    price = StockPrice(
                        date=str(row["Date"]),
                        open=float(row["Open"]),
                        high=float(row["High"]),
                        low=float(row["Low"]),
                        close=float(row["Close"]),
                        volume=int(row["Volume"]),
                        ticker=sym,
                    )
                    session.add(price)
                    inserted += 1

                session.commit()
                results[sym] = {"status": "ok", "rows_inserted": inserted}

            except Exception as exc:
                results[sym] = {"status": "error", "reason": str(exc)}

    return {"fetch_results": results, "timestamp": datetime.utcnow().isoformat()}


# ── Route 4: Latest price bar ─────────────────────────────────────────────────
@app.get("/stocks/{ticker}/latest", response_model=StockPriceRead, tags=["Stocks"])
def get_latest(ticker: str):
    """
    Return the most recent OHLCV bar for the given ticker.
    Touches DB: SELECT * FROM stock_prices WHERE ticker=? ORDER BY date DESC LIMIT 1.
    """
    ticker = ticker.upper()
    with Session(engine) as session:
        row = session.exec(
            select(StockPrice)
            .where(StockPrice.ticker == ticker)
            .order_by(StockPrice.date.desc())
            .limit(1)
        ).first()

    if not row:
        raise HTTPException(status_code=404,
                            detail=f"No data found for '{ticker}'.")
    return row


# ── Route 5: Summary stats ────────────────────────────────────────────────────
@app.get("/stocks/{ticker}/summary", response_model=SummaryResponse, tags=["Stocks"])
def get_summary(ticker: str):
    """
    Return summary statistics for the given ticker (52W high/low, avg volume, etc).
    Touches DB: aggregation query over stock_prices for the ticker.
    """
    ticker = ticker.upper()
    with Session(engine) as session:
        rows = session.exec(
            select(StockPrice)
            .where(StockPrice.ticker == ticker)
            .order_by(StockPrice.date.desc())
        ).all()

    if not rows:
        raise HTTPException(status_code=404,
                            detail=f"No data found for '{ticker}'.")

    closes  = [r.close  for r in rows]
    volumes = [r.volume for r in rows]
    dates   = [r.date   for r in rows]

    last_252 = rows[:252]
    h52w = max(r.high for r in last_252)
    l52w = min(r.low  for r in last_252)

    return SummaryResponse(
        ticker=ticker,
        total_bars=len(rows),
        first_date=min(dates),
        last_date=max(dates),
        latest_close=closes[0],
        high_52w=round(h52w, 2),
        low_52w=round(l52w, 2),
        avg_volume=int(sum(volumes) / len(volumes)),
    )
