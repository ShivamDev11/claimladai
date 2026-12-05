"""
tests/test_kb_sources.py — Tests for sources.yaml loading and validation.
"""
from __future__ import annotations

import pytest
import yaml

from app.kb.settings import KBSettings
from app.kb.sources import SourceValidationError, load_sources


def _write_yaml(tmp_path, data):
    """Write a sources.yaml file and return its path."""
    path = tmp_path / "sources.yaml"
    path.write_text(yaml.dump(data, default_flow_style=False), encoding="utf-8")
    return str(path)


def _make_settings(tmp_path=None, **overrides) -> KBSettings:
    """Create test settings without reading .env."""
    kb_dir = str(tmp_path / "kb") if tmp_path else "data/kb"
    defaults = {
        "_env_file": None,
        "use_fake_embeddings": True,
        "kb_dir": kb_dir,
        "allowed_domains": "irdai.gov.in,cioins.co.in",
    }
    defaults.update(overrides)
    return KBSettings(**defaults)


class TestSourcesValid:
    def test_valid_source(self, tmp_path):
        data = {
            "sources": [
                {
                    "id": "test-reg-1",
                    "title": "TEST REGULATION 1",
                    "authority": "TEST_AUTHORITY",
                    "doc_type": "regulation",
                    "url": "https://irdai.gov.in/test-doc.pdf",
                    "local_file": "test-doc.pdf",
                    "effective_date": "1st January 2099",
                    "language": "en",
                    "topics": ["test topic"],
                }
            ]
        }
        path = _write_yaml(tmp_path, data)
        settings = _make_settings(tmp_path)
        sources = load_sources(path, settings=settings)
        assert len(sources) == 1
        assert sources[0].id == "test-reg-1"
        assert sources[0].title == "TEST REGULATION 1"
        assert sources[0].authority == "TEST_AUTHORITY"
        assert sources[0].doc_type == "regulation"
        assert sources[0].topics == ["test topic"]

    def test_empty_list_is_valid(self, tmp_path):
        data = {"sources": []}
        path = _write_yaml(tmp_path, data)
        settings = _make_settings(tmp_path)
        sources = load_sources(path, settings=settings)
        assert sources == []

    def test_empty_yaml_is_valid(self, tmp_path):
        path = tmp_path / "sources.yaml"
        path.write_text("", encoding="utf-8")
        settings = _make_settings(tmp_path)
        sources = load_sources(str(path), settings=settings)
        assert sources == []

    def test_gov_in_suffix_allowed(self, tmp_path):
        """Any host ending in .gov.in should be allowed."""
        data = {
            "sources": [
                {
                    "id": "test-gov-in",
                    "title": "TEST GOV IN DOC",
                    "authority": "TEST",
                    "doc_type": "other",
                    "url": "https://someoffice.gov.in/doc.pdf",
                }
            ]
        }
        path = _write_yaml(tmp_path, data)
        settings = _make_settings(tmp_path)
        sources = load_sources(path, settings=settings)
        assert len(sources) == 1


class TestSourcesInvalid:
    def test_missing_required_field(self, tmp_path):
        data = {
            "sources": [
                {
                    "id": "test-missing",
                    # title is missing
                    "authority": "TEST",
                    "doc_type": "regulation",
                    "url": "https://irdai.gov.in/test.pdf",
                }
            ]
        }
        path = _write_yaml(tmp_path, data)
        settings = _make_settings(tmp_path)
        with pytest.raises(SourceValidationError) as exc_info:
            load_sources(path, settings=settings)
        assert "title" in str(exc_info.value)

    def test_duplicate_id(self, tmp_path):
        entry = {
            "id": "dup-id",
            "title": "TEST DOC",
            "authority": "TEST",
            "doc_type": "regulation",
            "url": "https://irdai.gov.in/test.pdf",
        }
        data = {"sources": [entry, dict(entry)]}
        path = _write_yaml(tmp_path, data)
        settings = _make_settings(tmp_path)
        with pytest.raises(SourceValidationError) as exc_info:
            load_sources(path, settings=settings)
        assert "duplicate" in str(exc_info.value).lower()

    def test_non_https_url(self, tmp_path):
        data = {
            "sources": [
                {
                    "id": "test-http",
                    "title": "TEST DOC",
                    "authority": "TEST",
                    "doc_type": "regulation",
                    "url": "http://irdai.gov.in/test.pdf",
                }
            ]
        }
        path = _write_yaml(tmp_path, data)
        settings = _make_settings(tmp_path)
        with pytest.raises(SourceValidationError) as exc_info:
            load_sources(path, settings=settings)
        assert "https" in str(exc_info.value).lower()

    def test_domain_not_allowed(self, tmp_path):
        data = {
            "sources": [
                {
                    "id": "test-bad-domain",
                    "title": "TEST DOC",
                    "authority": "TEST",
                    "doc_type": "regulation",
                    "url": "https://evil.example.com/test.pdf",
                }
            ]
        }
        path = _write_yaml(tmp_path, data)
        settings = _make_settings(tmp_path)
        with pytest.raises(SourceValidationError) as exc_info:
            load_sources(path, settings=settings)
        assert "evil.example.com" in str(exc_info.value)

    def test_all_errors_reported_together(self, tmp_path):
        """Multiple errors should be collected and reported at once."""
        data = {
            "sources": [
                {
                    "id": "err-1",
                    # missing title
                    "authority": "TEST",
                    "doc_type": "regulation",
                    "url": "http://evil.example.com/bad",
                },
                {
                    "id": "err-1",  # duplicate
                    "title": "TEST",
                    "authority": "TEST",
                    "doc_type": "regulation",
                    "url": "https://irdai.gov.in/ok.pdf",
                },
            ]
        }
        path = _write_yaml(tmp_path, data)
        settings = _make_settings(tmp_path)
        with pytest.raises(SourceValidationError) as exc_info:
            load_sources(path, settings=settings)
        errors_str = str(exc_info.value)
        # Should contain errors about: missing title, http, bad domain, duplicate
        assert "title" in errors_str
        assert "https" in errors_str.lower() or "http" in errors_str.lower()
        assert "duplicate" in errors_str.lower()
