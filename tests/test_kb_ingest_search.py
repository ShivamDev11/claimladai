"""
tests/test_kb_ingest_search.py — Integration tests for ingest and search.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from app.kb.kb import KnowledgeBase
from app.kb.settings import KBSettings


def _make_settings(tmp_path) -> KBSettings:
    return KBSettings(
        _env_file=None,
        use_fake_embeddings=True,
        kb_dir=str(tmp_path / "kb"),
        allowed_domains="irdai.gov.in,cioins.co.in",
    )


def _write_sources(tmp_path, sources_list):
    """Write sources.yaml and return its path."""
    yaml_path = tmp_path / "sources.yaml"
    yaml_path.write_text(
        yaml.dump({"sources": sources_list}, default_flow_style=False),
        encoding="utf-8",
    )
    return str(yaml_path)


def _write_text_file(tmp_path, filename, content):
    """Write a text file under a mock data/raw/ directory."""
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir(exist_ok=True)
    path = raw_dir / filename
    path.write_text(content, encoding="utf-8")
    return str(raw_dir)


# A synthetic source for testing
_SYNTHETIC_SOURCE = {
    "id": "test-synth-1",
    "title": "TEST SYNTHETIC REGULATION",
    "authority": "TEST_AUTHORITY",
    "doc_type": "regulation",
    "url": "https://irdai.gov.in/test-synthetic.pdf",
    "local_file": "test-synth.txt",
    "effective_date": "1st January 2099",
    "language": "en",
    "topics": ["test topic", "synthetic"],
}

_SYNTHETIC_TEXT = (
    "TEST RULE 1: The insurer must acknowledge every claim within the prescribed period.\n\n"
    "TEST RULE 2: If the claim is not settled within the specified timeframe, "
    "the insured may escalate the matter.\n\n"
    "TEST RULE 3: The grievance redressal mechanism must be clearly communicated "
    "to all policyholders at the time of policy issuance.\n\n"
    "TEST RULE 4: No claim shall be rejected without providing written reasons "
    "citing the specific policy clause.\n"
)


class TestIngestAndSearch:
    def test_ingest_text_file_and_search(self, tmp_path):
        """Ingest a synthetic text file and verify search returns expected results."""
        settings = _make_settings(tmp_path)
        raw_dir = _write_text_file(tmp_path, "test-synth.txt", _SYNTHETIC_TEXT)
        yaml_path = _write_sources(tmp_path, [_SYNTHETIC_SOURCE])

        # Monkey-patch the raw dir in providers
        import app.kb.providers as prov
        orig_init = prov.LocalFileProvider.__init__

        def patched_init(self, base_dir="data/raw"):
            orig_init(self, base_dir=raw_dir)

        prov.LocalFileProvider.__init__ = patched_init
        try:
            kb = KnowledgeBase(settings=settings)
            report = kb.ingest(sources_yaml=yaml_path)
        finally:
            prov.LocalFileProvider.__init__ = orig_init

        # Check report
        assert len(report.sources) == 1
        assert report.sources[0].status == "ingested"
        assert report.sources[0].chunks > 0
        assert report.total_chunks > 0

        # Search
        hits = kb.search("claim rejection written reasons")
        assert len(hits) > 0

        # Verify metadata
        hit = hits[0]
        assert hit.source_id == "test-synth-1"
        assert hit.title == "TEST SYNTHETIC REGULATION"
        assert hit.authority == "TEST_AUTHORITY"
        assert hit.doc_type == "regulation"

        # Verify text is verbatim (not the embedding text)
        assert "TEST RULE" in hit.text

    def test_unchanged_source_skipped(self, tmp_path):
        """A source whose content hash hasn't changed should be skipped."""
        settings = _make_settings(tmp_path)
        raw_dir = _write_text_file(tmp_path, "test-synth.txt", _SYNTHETIC_TEXT)
        yaml_path = _write_sources(tmp_path, [_SYNTHETIC_SOURCE])

        import app.kb.providers as prov
        orig_init = prov.LocalFileProvider.__init__

        def patched_init(self, base_dir="data/raw"):
            orig_init(self, base_dir=raw_dir)

        prov.LocalFileProvider.__init__ = patched_init
        try:
            kb = KnowledgeBase(settings=settings)

            # First ingest
            report1 = kb.ingest(sources_yaml=yaml_path)
            assert report1.sources[0].status == "ingested"

            # Second ingest — should skip
            report2 = kb.ingest(sources_yaml=yaml_path)
            assert report2.sources[0].status == "skipped"
        finally:
            prov.LocalFileProvider.__init__ = orig_init

    def test_changed_source_replaces_old_chunks(self, tmp_path):
        """When a source's content changes, old chunks should be replaced."""
        settings = _make_settings(tmp_path)
        raw_dir = tmp_path / "raw"
        raw_dir.mkdir(exist_ok=True)
        (raw_dir / "test-synth.txt").write_text(_SYNTHETIC_TEXT, encoding="utf-8")
        yaml_path = _write_sources(tmp_path, [_SYNTHETIC_SOURCE])

        import app.kb.providers as prov
        orig_init = prov.LocalFileProvider.__init__

        def patched_init(self, base_dir="data/raw"):
            orig_init(self, base_dir=str(raw_dir))

        prov.LocalFileProvider.__init__ = patched_init
        try:
            kb = KnowledgeBase(settings=settings)

            # First ingest
            report1 = kb.ingest(sources_yaml=yaml_path)
            old_chunks = report1.total_chunks

            # Change the file content
            new_text = "TEST RULE UPDATED: Completely different content for verification.\n"
            (raw_dir / "test-synth.txt").write_text(new_text, encoding="utf-8")

            # Re-ingest with --force
            report2 = kb.ingest(sources_yaml=yaml_path, force=True)
            assert report2.sources[0].status == "ingested"

            # Search should find new content, not old
            hits = kb.search("UPDATED different content")
            assert len(hits) > 0
            assert any("UPDATED" in h.text for h in hits)

            # Old content should not be found
            old_hits = kb.search("grievance redressal mechanism")
            # The old text should not be in any hit
            for h in old_hits:
                assert "grievance redressal" not in h.text.lower() or h.score < 0.5
        finally:
            prov.LocalFileProvider.__init__ = orig_init

    def test_one_failing_source_does_not_stop_another(self, tmp_path):
        """A failing source should not prevent other sources from being ingested."""
        settings = _make_settings(tmp_path)
        raw_dir = tmp_path / "raw"
        raw_dir.mkdir(exist_ok=True)
        (raw_dir / "test-synth.txt").write_text(_SYNTHETIC_TEXT, encoding="utf-8")
        # Note: "missing-file.txt" does NOT exist

        sources = [
            {
                "id": "test-fail",
                "title": "TEST FAILING SOURCE",
                "authority": "TEST",
                "doc_type": "regulation",
                "url": "https://irdai.gov.in/fail.pdf",
                "local_file": "missing-file.txt",
            },
            _SYNTHETIC_SOURCE,
        ]
        yaml_path = _write_sources(tmp_path, sources)

        import app.kb.providers as prov
        orig_init = prov.LocalFileProvider.__init__

        def patched_init(self, base_dir="data/raw"):
            orig_init(self, base_dir=str(raw_dir))

        prov.LocalFileProvider.__init__ = patched_init
        try:
            kb = KnowledgeBase(settings=settings)
            report = kb.ingest(sources_yaml=yaml_path)

            statuses = {s.source_id: s.status for s in report.sources}
            assert statuses["test-fail"] == "failed"
            assert statuses["test-synth-1"] == "ingested"
        finally:
            prov.LocalFileProvider.__init__ = orig_init

    def test_filters_work(self, tmp_path):
        """Search with filters should return only matching results."""
        settings = _make_settings(tmp_path)
        raw_dir = tmp_path / "raw"
        raw_dir.mkdir(exist_ok=True)
        (raw_dir / "test-synth.txt").write_text(_SYNTHETIC_TEXT, encoding="utf-8")

        second_text = "TEST GUIDELINE 1: Different authority guideline for testing.\n"
        (raw_dir / "test-guide.txt").write_text(second_text, encoding="utf-8")

        sources = [
            _SYNTHETIC_SOURCE,
            {
                "id": "test-guide-1",
                "title": "TEST GUIDELINE DOC",
                "authority": "OTHER_AUTHORITY",
                "doc_type": "guideline",
                "url": "https://irdai.gov.in/test-guide.pdf",
                "local_file": "test-guide.txt",
            },
        ]
        yaml_path = _write_sources(tmp_path, sources)

        import app.kb.providers as prov
        orig_init = prov.LocalFileProvider.__init__

        def patched_init(self, base_dir="data/raw"):
            orig_init(self, base_dir=str(raw_dir))

        prov.LocalFileProvider.__init__ = patched_init
        try:
            kb = KnowledgeBase(settings=settings)
            kb.ingest(sources_yaml=yaml_path)

            # Filter by authority
            hits = kb.search("test", filters={"authority": "OTHER_AUTHORITY"})
            for h in hits:
                assert h.authority == "OTHER_AUTHORITY"

            # Filter by doc_type
            hits = kb.search("test", filters={"doc_type": "guideline"})
            for h in hits:
                assert h.doc_type == "guideline"
        finally:
            prov.LocalFileProvider.__init__ = orig_init

    def test_empty_kb_search_returns_empty(self, tmp_path):
        """Searching an empty KB should return an empty list, not crash."""
        settings = _make_settings(tmp_path)
        kb = KnowledgeBase(settings=settings)
        hits = kb.search("anything at all")
        assert hits == []

    def test_devanagari_page_skipped_for_english_source(self, tmp_path):
        """For sources with language 'en', skip mostly-Devanagari pages (>20% letters)."""
        settings = _make_settings(tmp_path)
        raw_dir = tmp_path / "raw"
        raw_dir.mkdir(exist_ok=True)

        # Mock a provider that returns 2 pages: Page 1 in Hindi, Page 2 in English
        from app.kb.providers import Page
        hindi_text = "बीमा विनियामक और विकास प्राधिकरण द्वारा जारी स्वास्थ्य बीमा मास्टर परिपत्र नियम।"
        english_text = "1. CLAUSE ONE: Insurer must settle valid claims within the prescribed timeline."

        hindi_source = {
            "id": "test-bilingual",
            "title": "TEST BILINGUAL CIRCULAR",
            "authority": "TEST_AUTHORITY",
            "doc_type": "regulation",
            "url": "https://irdai.gov.in/test-bilingual.pdf",
            "local_file": "bilingual.txt",
            "language": "en",
        }
        yaml_path = _write_sources(tmp_path, [hindi_source])

        import app.kb.providers as prov
        orig_fetch = prov.LocalFileProvider.fetch

        def mock_fetch(self, source):
            return [
                Page(page_number=1, heading=None, text=hindi_text),
                Page(page_number=2, heading=None, text=english_text),
            ]

        prov.LocalFileProvider.fetch = mock_fetch
        try:
            kb = KnowledgeBase(settings=settings)
            report = kb.ingest(sources_yaml=yaml_path)

            assert len(report.sources) == 1
            sr = report.sources[0]
            assert sr.status == "ingested"
            assert sr.pages_skipped_non_english == 1

            # Only Page 2 English text should be indexed
            hits = kb.search("prescribed timeline")
            assert len(hits) > 0
            assert "CLAUSE ONE" in hits[0].text
            assert hits[0].page_start == 2
        finally:
            prov.LocalFileProvider.fetch = orig_fetch

    def test_rebuild_with_different_embedding_model(self, tmp_path):
        """Build a collection in fake mode, then run ingest with rebuild=True
        under a different model name and assert it succeeds and the old chunks are gone."""
        # 1. Ingest under default fake model name ("fake-embedder")
        settings_1 = _make_settings(tmp_path)
        raw_dir = tmp_path / "raw"
        raw_dir.mkdir(exist_ok=True)
        (raw_dir / "test-synth.txt").write_text(_SYNTHETIC_TEXT, encoding="utf-8")
        yaml_path = _write_sources(tmp_path, [_SYNTHETIC_SOURCE])

        import app.kb.providers as prov
        orig_init = prov.LocalFileProvider.__init__

        def patched_init(self, base_dir="data/raw"):
            orig_init(self, base_dir=str(raw_dir))

        prov.LocalFileProvider.__init__ = patched_init
        try:
            kb1 = KnowledgeBase(settings=settings_1)
            report1 = kb1.ingest(sources_yaml=yaml_path)
            assert report1.sources[0].status == "ingested"
            assert kb1.stats().embed_model == "fake-embedder"
            assert kb1.stats().total_chunks > 0

            # 2. Ingest without rebuild under different model name should fail with mismatch
            settings_2 = KBSettings(
                _env_file=None,
                use_fake_embeddings=True,
                embed_model="different-embed-model",
                kb_dir=str(tmp_path / "kb"),
                allowed_domains="irdai.gov.in,cioins.co.in",
            )
            kb2_no_rebuild = KnowledgeBase(settings=settings_2)
            report_fail = kb2_no_rebuild.ingest(sources_yaml=yaml_path, rebuild=False)
            assert len(report_fail.sources) > 0
            assert report_fail.sources[0].status == "failed"
            error_msg = report_fail.sources[0].error or ""
            assert "fake-embedder" in error_msg
            assert "different-embed-model" in error_msg
            assert "Run: python scripts/kb_ingest.py --rebuild" in error_msg

            # 3. Ingest WITH rebuild=True under the different model name must succeed
            new_text = "NEW TEST RULE 1: Fresh content for the new model indexing.\n"
            (raw_dir / "test-synth.txt").write_text(new_text, encoding="utf-8")

            kb2_rebuild = KnowledgeBase(settings=settings_2)
            report2 = kb2_rebuild.ingest(sources_yaml=yaml_path, rebuild=True)
            assert report2.sources[0].status == "ingested"
            assert report2.embed_model == "different-embed-model"

            # Verify collection now reflects new model
            stats2 = kb2_rebuild.stats()
            assert stats2.embed_model == "different-embed-model"
            assert stats2.total_chunks > 0

            # Verify old chunks are gone and only new text exists
            hits = kb2_rebuild.search("Fresh content")
            assert len(hits) > 0
            assert "NEW TEST RULE" in hits[0].text

            # Old text from the first run should not be found
            old_hits = kb2_rebuild.search("prescribed period")
            for h in old_hits:
                assert "prescribed period" not in h.text
        finally:
            prov.LocalFileProvider.__init__ = orig_init


class TestAPIEndpoints:
    """Test the FastAPI router endpoints."""

    @pytest.fixture
    def client(self, tmp_path, monkeypatch):
        """Create a test client with fake embeddings and isolated settings."""
        monkeypatch.setenv("USE_FAKE_EMBEDDINGS", "true")
        monkeypatch.setenv("KB_DIR", str(tmp_path / "kb"))
        monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
        monkeypatch.setenv("LLM_MODEL", "test-model")
        monkeypatch.setenv("USE_FAKE_LLM", "true")

        from app.kb.settings import get_kb_settings
        get_kb_settings.cache_clear()

        # Reset the router's KB singleton with isolated test settings
        import app.kb.router as router_mod
        router_mod._kb = KnowledgeBase(settings=_make_settings(tmp_path))

        from httpx import ASGITransport, AsyncClient
        from app.main import app

        transport = ASGITransport(app=app)
        return AsyncClient(transport=transport, base_url="http://test")

    @pytest.mark.asyncio
    async def test_stats_503_before_ingest(self, client):
        async with client as c:
            resp = await c.get("/kb/stats")
            assert resp.status_code == 503
            data = resp.json()
            assert "error" in data

    @pytest.mark.asyncio
    async def test_search_503_before_ingest(self, client):
        async with client as c:
            resp = await c.get("/kb/search", params={"q": "test"})
            assert resp.status_code == 503
            data = resp.json()
            assert "error" in data

    @pytest.mark.asyncio
    async def test_stats_200_after_ingest(self, client, tmp_path):
        """After ingesting, /kb/stats should return 200."""
        raw_dir = tmp_path / "raw"
        raw_dir.mkdir(exist_ok=True)
        (raw_dir / "test-synth.txt").write_text(_SYNTHETIC_TEXT, encoding="utf-8")
        yaml_path = _write_sources(tmp_path, [_SYNTHETIC_SOURCE])

        import app.kb.providers as prov
        orig_init = prov.LocalFileProvider.__init__

        def patched_init(self, base_dir="data/raw"):
            orig_init(self, base_dir=str(raw_dir))

        prov.LocalFileProvider.__init__ = patched_init
        try:
            # Reset router KB with isolated test settings and ingest
            import app.kb.router as router_mod
            router_mod._kb = KnowledgeBase(settings=_make_settings(tmp_path))
            router_mod._kb.ingest(sources_yaml=yaml_path)

            async with client as c:
                resp = await c.get("/kb/stats")
                assert resp.status_code == 200
                data = resp.json()
                assert data["total_chunks"] > 0

                resp2 = await c.get("/kb/search", params={"q": "claim rejection"})
                assert resp2.status_code == 200
                data2 = resp2.json()
                assert "results" in data2
                assert len(data2["results"]) > 0
                assert "pages" in data2["results"][0]
                assert data2["results"][0]["pages"].startswith("Page")
        finally:
            prov.LocalFileProvider.__init__ = orig_init


class TestModule2PageRangeAndGrep:
    """Tests for page range formatting, --full flag, and kb_grep."""

    def test_format_pages_helper(self):
        from app.kb.kb import KBHit, format_pages

        assert format_pages(23, 24) == "Pages 23-24"
        assert format_pages(23, 23) == "Page 23"
        assert format_pages(23, None) == "Page 23"
        assert format_pages(None, None) == "Page unknown"

        hit_multi = KBHit(
            text="multi page chunk",
            score=0.9,
            source_id="test-s",
            title="Title",
            authority="Auth",
            doc_type="reg",
            url="https://irdai.gov.in/test.pdf",
            page_start=23,
            page_end=24,
            section_label=None,
            effective_date=None,
        )
        assert hit_multi.pages == "Pages 23-24"

        hit_single = KBHit(
            text="single page chunk",
            score=0.9,
            source_id="test-s",
            title="Title",
            authority="Auth",
            doc_type="reg",
            url="https://irdai.gov.in/test.pdf",
            page_start=23,
            page_end=23,
            section_label=None,
            effective_date=None,
        )
        assert hit_single.pages == "Page 23"

    def test_kb_grep_keyword_search(self, tmp_path):
        """kb.grep performs case-insensitive keyword search without embeddings."""
        kb = KnowledgeBase(settings=_make_settings(tmp_path))
        raw_dir = tmp_path / "raw"
        raw_dir.mkdir(exist_ok=True)

        long_text = (
            "TEST RULE 1: An insurer shall convey decision within prescribed time.\n\n"
            "TEST RULE 2: Where a claim is rejected, the insurer shall communicate the "
            "WRITTEN REASONS for such rejection to the claimant within 30 days.\n\n"
            "TEST RULE 3: Insurer grievance redressal officer contact details must be published."
        )
        (raw_dir / "test-synth.txt").write_text(long_text, encoding="utf-8")
        yaml_path = _write_sources(tmp_path, [_SYNTHETIC_SOURCE])

        import app.kb.providers as prov
        orig_init = prov.LocalFileProvider.__init__

        def patched_init(self, base_dir="data/raw"):
            orig_init(self, base_dir=str(raw_dir))

        prov.LocalFileProvider.__init__ = patched_init
        try:
            kb.ingest(sources_yaml=yaml_path)
            assert kb.is_ready()

            # Case-insensitive grep match
            matches = kb.grep("written reasons")
            assert len(matches) > 0
            m = matches[0]
            assert m.source_id == "test-synth-1"
            assert "written reasons" in m.snippet.lower()
            assert len(m.snippet) <= 200
            assert m.pages.startswith("Page")

            # Match in uppercase query
            upper_matches = kb.grep("DECISION WITHIN PRESCRIBED TIME")
            assert len(upper_matches) > 0

            # Source filter: matching source
            filtered_match = kb.grep("written reasons", source_id="test-synth-1")
            assert len(filtered_match) > 0

            # Source filter: non-matching source
            filtered_empty = kb.grep("written reasons", source_id="non-existent-source")
            assert len(filtered_empty) == 0

            # Non-existent keyword returns empty list
            nomatch = kb.grep("nonexistent xyz 12345 keyword")
            assert len(nomatch) == 0
        finally:
            prov.LocalFileProvider.__init__ = orig_init

    def test_kb_grep_cli(self, tmp_path, capsys, monkeypatch):
        """scripts/kb_grep.py CLI prints source, pages and snippet."""
        kb = KnowledgeBase(settings=_make_settings(tmp_path))
        raw_dir = tmp_path / "raw"
        raw_dir.mkdir(exist_ok=True)

        text = "TEST RULE: Grievance redressal committee shall acknowledge complaint within 3 days."
        (raw_dir / "test-synth.txt").write_text(text, encoding="utf-8")
        yaml_path = _write_sources(tmp_path, [_SYNTHETIC_SOURCE])

        import app.kb.providers as prov
        orig_init = prov.LocalFileProvider.__init__

        def patched_init(self, base_dir="data/raw"):
            orig_init(self, base_dir=str(raw_dir))

        prov.LocalFileProvider.__init__ = patched_init
        try:
            kb.ingest(sources_yaml=yaml_path)

            import scripts.kb_grep as grep_mod

            # Monkeypatch KnowledgeBase inside grep_mod to use test settings
            monkeypatch.setattr(grep_mod, "KnowledgeBase", lambda: kb)

            # Test successful grep
            monkeypatch.setattr("sys.argv", ["kb_grep.py", "grievance redressal"])
            grep_mod.main()
            out = capsys.readouterr().out
            assert "Source:  test-synth-1" in out
            assert "Pages:   Page" in out
            assert "Snippet:" in out

            # Test no matches
            monkeypatch.setattr("sys.argv", ["kb_grep.py", "nonexistent_query"])
            grep_mod.main()
            out2 = capsys.readouterr().out
            assert "No matches found" in out2
        finally:
            prov.LocalFileProvider.__init__ = orig_init

    def test_kb_search_cli_full_flag_and_pages(self, tmp_path, capsys, monkeypatch):
        """scripts/kb_search.py --full prints full text and pages range."""
        kb = KnowledgeBase(settings=_make_settings(tmp_path))
        raw_dir = tmp_path / "raw"
        raw_dir.mkdir(exist_ok=True)

        # Create a text with > 300 chars to test --full vs truncated
        text = "TEST RULE HEADING\n\n" + ("Detailed regulatory text about claim procedure. " * 15)
        (raw_dir / "test-synth.txt").write_text(text, encoding="utf-8")
        yaml_path = _write_sources(tmp_path, [_SYNTHETIC_SOURCE])

        import app.kb.providers as prov
        orig_init = prov.LocalFileProvider.__init__

        def patched_init(self, base_dir="data/raw"):
            orig_init(self, base_dir=str(raw_dir))

        prov.LocalFileProvider.__init__ = patched_init
        try:
            kb.ingest(sources_yaml=yaml_path)

            import scripts.kb_search as search_mod
            monkeypatch.setattr(search_mod, "KnowledgeBase", lambda: kb)

            # Search with --full
            monkeypatch.setattr("sys.argv", ["kb_search.py", "claim procedure", "--full"])
            search_mod.main()
            out_full = capsys.readouterr().out
            assert "Pages:   Page" in out_full
            assert "…" not in out_full
            assert "Detailed regulatory text about claim procedure." in out_full

            # Search without --full truncates if text > 300 chars
            monkeypatch.setattr("sys.argv", ["kb_search.py", "claim procedure"])
            search_mod.main()
            out_trunc = capsys.readouterr().out
            assert "Pages:   Page" in out_trunc
            assert "…" in out_trunc
        finally:
            prov.LocalFileProvider.__init__ = orig_init

