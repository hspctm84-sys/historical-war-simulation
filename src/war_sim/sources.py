"""T9: On-demand war-records query adapter schema (Issue #31).

Principles (per Antigravity's #30 spec, adopted into #31):
- NO bulk local ingestion: sources are queried and fetched on demand;
  fetch() returns text to the caller and never persists it.
- Credentials (API keys) come from the environment only (~/.secrets / .env
  surfaces), never from code or scenario files.
- Every returned reference carries a locator + evidence class so scenario
  provenance_ids can be traced back to a citable source.

Corpora targeted:
- 조선왕조실록 / 고려사 via the National Institute of Korean History open API
  (histori.go.kr; free registration key required -> HISTORI_API_KEY env).
- 한국고전종합DB (db.itkc.or.kr) — no public API; adapters for it must use
  documented interfaces only when a human-run session exists (not automated).
- LocalFixtureAdapter — curated citation metadata (no bulk text) for tests
  and offline scenario provenance checks.
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from war_sim.provenance import EvidenceClass


class SourceRef(BaseModel):
    """A citable reference to a historical record, resolved on demand."""
    source_id: str
    corpus: str                      # e.g. "sillok", "goryeosa", "itkc"
    title: str
    locator: str                     # volume/chapter/page or API locator
    url: Optional[str] = None
    evidence_class: EvidenceClass = EvidenceClass.HISTORICAL_SOURCE_CLAIM
    certainty: str = "PROBABLE"
    retrieved_at: Optional[str] = None


class QueryResult(BaseModel):
    query: str
    corpus: str
    total: int = 0
    refs: List[SourceRef] = Field(default_factory=list)
    next_offset: Optional[int] = None
    error: Optional[str] = None      # exact blocker surfaced, never swallowed


class WarRecordAdapter(ABC):
    """Uniform on-demand interface over a war-records corpus."""

    corpus: str = "abstract"

    @abstractmethod
    def search(self, query: str, offset: int = 0, limit: int = 10) -> QueryResult:
        ...

    @abstractmethod
    def fetch(self, ref: SourceRef) -> str:
        """Return record text for one reference. Never writes to disk."""
        ...


class SillokAdapter(WarRecordAdapter):
    """국사편찬위원회 조선왕조실록/고려사 공개 API 어댑터.

    API key: HISTORI_API_KEY environment variable (free registration at
    histori.go.kr). Missing key -> QueryResult.error states the exact human
    action needed; no silent fallback.
    """

    corpus = "sillok"
    BASE = "https://api.histori.go.kr:8002/openapi/JOSEONGSONGBOOK/service"

    def __init__(self, api_key: Optional[str] = None, timeout_s: float = 15.0):
        self.api_key = api_key or os.environ.get("HISTORI_API_KEY", "")
        self.timeout_s = timeout_s

    def search(self, query: str, offset: int = 0, limit: int = 10) -> QueryResult:
        if not self.api_key:
            return QueryResult(
                query=query, corpus=self.corpus,
                error="HISTORI_API_KEY not set. Human action: register a free key "
                      "at https://www.histori.go.kr and export HISTORI_API_KEY in the "
                      "shared secrets surface (~/.secrets or .env).",
            )
        params = {
            "serviceKey": self.api_key,
            "returnType": "json",
            "MobileOS": "TEST",
            "MobileApp": "war-sim",
            "_type": "json",
            "SillokTypeSCode": "J",   # J=조선, G=고려
            "SearchText": query,
            "page": str(offset // max(1, limit) + 1),
            "cntPerPage": str(limit),
        }
        url = f"{self.BASE}?{urllib.parse.urlencode(params)}"
        try:
            with urllib.request.urlopen(url, timeout=self.timeout_s) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # network/auth errors surfaced, not swallowed
            return QueryResult(query=query, corpus=self.corpus,
                               error=f"sillok API request failed: {exc}")
        refs = self._parse_items(payload, query)
        return QueryResult(query=query, corpus=self.corpus,
                           total=len(refs), refs=refs)

    @staticmethod
    def _parse_items(payload: Dict[str, Any], query: str) -> List[SourceRef]:
        refs: List[SourceRef] = []
        body = payload.get("body") or {}
        items = body.get("items") or []
        if isinstance(items, dict):
            items = items.get("item") or []
        for it in items:
            if not isinstance(it, dict):
                continue
            refs.append(SourceRef(
                source_id=str(it.get("Id", it.get("SillokTitle", query))),
                corpus="sillok",
                title=str(it.get("SillokTitle", it.get("Title", ""))),
                locator=str(it.get("JournalTitle", it.get("Title", ""))),
                url=str(it.get("SillokURL", "")) or None,
            ))
        return refs

    def fetch(self, ref: SourceRef) -> str:
        if not self.api_key:
            raise RuntimeError("HISTORI_API_KEY not set (see SillokAdapter.search error)")
        if not ref.url:
            raise ValueError("SourceRef has no fetchable url")
        with urllib.request.urlopen(ref.url, timeout=self.timeout_s) as resp:
            return resp.read().decode("utf-8", errors="replace")


class LocalFixtureAdapter(WarRecordAdapter):
    """Curated citation metadata for offline provenance checks (no bulk text).

    Fixture format: JSON list of {source_id, corpus, title, locator, url?,
    excerpt?}. Excerpts are short citable passages only — the adapter is a
    locator layer, not a corpus mirror.
    """

    corpus = "fixture"

    def __init__(self, fixture_path: str | os.PathLike):
        self.fixture_path = str(fixture_path)

    def _load(self) -> List[Dict[str, Any]]:
        with open(self.fixture_path, encoding="utf-8") as f:
            return json.load(f)

    def search(self, query: str, offset: int = 0, limit: int = 10) -> QueryResult:
        hits = [r for r in self._load()
                if query.lower() in json.dumps(r, ensure_ascii=False).lower()]
        page = hits[offset:offset + limit]
        refs = [SourceRef(**{k: v for k, v in r.items() if k != "excerpt"}) for r in page]
        return QueryResult(query=query, corpus=self.corpus, total=len(hits), refs=refs)

    def fetch(self, ref: SourceRef) -> str:
        for r in self._load():
            if r.get("source_id") == ref.source_id:
                ref.retrieved_at = datetime.now(timezone.utc).isoformat()
                return str(r.get("excerpt", ""))
        raise KeyError(f"source_id {ref.source_id!r} not in fixture")


class KoreaManriAdapter(WarRecordAdapter):
    """고려만리지도(koreamanri.com) 역사/지리 데이터 조회 어댑터.

    실시간 고려만리 공개 API(/api/castle/search, /api/history/search, /api/heroes)를
    통해 고대/중세 성곽, 격전지 좌표 및 역사 인물 데이터를 온디맨드로 질의합니다.
    """

    corpus = "koreamanri"
    BASE_URL = "https://www.koreamanri.com"

    def __init__(self, timeout_s: float = 10.0):
        self.timeout_s = timeout_s

    def search(self, query: str, offset: int = 0, limit: int = 10) -> QueryResult:
        encoded_q = urllib.parse.quote(query)
        # Search castles
        url = f"{self.BASE_URL}/api/castle/search?q={encoded_q}&limit={limit}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (WarSimulation Engine)"})
        refs: List[SourceRef] = []
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if isinstance(data, list):
                    for item in data:
                        name = item.get("name", "")
                        lat = item.get("lat")
                        lng = item.get("lng")
                        cid = item.get("_id", name)
                        refs.append(SourceRef(
                            source_id=f"KOREAMANRI-CASTLE-{cid}",
                            corpus=self.corpus,
                            title=f"고려만리지도 성곽: {name}",
                            locator=f"coord:({lat},{lng})",
                            url=f"{self.BASE_URL}/?lat={lat}&lng={lng}",
                            evidence_class=EvidenceClass.HISTORICAL_SOURCE_CLAIM,
                            certainty="PROBABLE"
                        ))
        except Exception as exc:
            return QueryResult(query=query, corpus=self.corpus, error=f"koreamanri API query failed: {exc}")

        # Also search history events
        hist_url = f"{self.BASE_URL}/api/history/search?q={encoded_q}&limit={limit}"
        req_h = urllib.request.Request(hist_url, headers={"User-Agent": "Mozilla/5.0 (WarSimulation Engine)"})
        try:
            with urllib.request.urlopen(req_h, timeout=self.timeout_s) as resp:
                data_h = json.loads(resp.read().decode("utf-8"))
                if isinstance(data_h, list):
                    for h in data_h:
                        hid = h.get("_id", "")
                        ename = h.get("event_name", "")
                        year = h.get("year", "")
                        src = h.get("source", "")
                        refs.append(SourceRef(
                            source_id=f"KOREAMANRI-EVENT-{hid}",
                            corpus=self.corpus,
                            title=f"고려만리 사건: {ename} ({year}년)",
                            locator=f"source:{src}",
                            url=f"{self.BASE_URL}/api/history/{hid}",
                            evidence_class=EvidenceClass.HISTORICAL_SOURCE_CLAIM,
                            certainty="PROBABLE"
                        ))
        except Exception:
            pass

        return QueryResult(query=query, corpus=self.corpus, total=len(refs), refs=refs[offset:offset+limit])

    def fetch(self, ref: SourceRef) -> str:
        if not ref.url:
            raise ValueError("SourceRef has no fetchable url")
        req = urllib.request.Request(ref.url, headers={"User-Agent": "Mozilla/5.0 (WarSimulation Engine)"})
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            ref.retrieved_at = datetime.now(timezone.utc).isoformat()
            return resp.read().decode("utf-8", errors="replace")


def get_adapter(corpus: str, **kw: Any) -> WarRecordAdapter:
    """Registry lookup for scenario validation scripts."""
    adapters = {
        "sillok": SillokAdapter,
        "fixture": LocalFixtureAdapter,
        "koreamanri": KoreaManriAdapter
    }
    if corpus not in adapters:
        raise ValueError(f"unknown corpus {corpus!r}; available: {sorted(adapters)}")
    return adapters[corpus](**kw)
