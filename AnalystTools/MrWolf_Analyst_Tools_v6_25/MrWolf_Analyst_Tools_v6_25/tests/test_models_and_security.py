import pytest
from pydantic import ValidationError

from mrwolf_analyst_tools.config import AnalystToolSettings
from mrwolf_analyst_tools.models import SaveFunctionalSpecRequest, SearchRequest
from mrwolf_analyst_tools.security import safe_url, sanitize_detail


def test_search_rejects_customer_data() -> None:
    with pytest.raises(ValidationError):
        SearchRequest(search="IRPLAST shipment status", searchMode="all")


def test_search_accepts_functional_english_terms() -> None:
    request = SearchRequest(search="shipment status", searchMode="all")
    assert request.top == 5


def test_filename_contract_is_strict() -> None:
    request = SaveFunctionalSpecRequest(
        fileName="IRPLAST-CR26-45.md",
        fileContent="# Specifica",
        featureName="Shipment status",
        team="BU2",
    )
    assert request.file_name == "IRPLAST-CR26-45.md"
    with pytest.raises(ValidationError):
        SaveFunctionalSpecRequest(
            fileName="../IRPLAST-CR26-45.md",
            fileContent="# Specifica",
            featureName="Shipment status",
            team="BU2",
        )


def test_secret_url_is_redacted() -> None:
    text = sanitize_detail("failure at https://flow.test/run?sig=super-secret&sv=1.0")
    assert "super-secret" not in text
    assert safe_url("https://flow.test/run?sig=secret") == "https://flow.test/run"


def test_settings_require_https() -> None:
    with pytest.raises(ValidationError):
        AnalystToolSettings(
            MRWOLF_SEARCH_ENDPOINT="http://search.example.test",
            MRWOLF_SEARCH_API_KEY="x",
            MRWOLF_SAVE_URL="https://flow.test/save?api-version=1&sp=x&sv=1&sig=x",
            MRWOLF_VERIFY_URL="https://flow.test/verify?api-version=1&sp=x&sv=1&sig=x",
        )
