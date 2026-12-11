from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

from .constants import SEARCH_SELECT, VALID_CUSTOMERS
from .security import validate_search_privacy

Team = Literal["BU1", "BU2", "BU3"]
SearchMode = Literal["all", "any"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, str_strip_whitespace=True)


class SearchRequest(StrictModel):
    search: str = Field(min_length=2, max_length=500)
    search_mode: SearchMode = Field(default="all", alias="searchMode")
    top: int = Field(default=5, ge=1, le=8)
    select: Literal[SEARCH_SELECT] = SEARCH_SELECT

    @field_validator("search")
    @classmethod
    def protect_query(cls, value: str) -> str:
        return validate_search_privacy(value)


class SearchHit(StrictModel):
    title: str = ""
    module: str = ""
    url: HttpUrl | None = None
    updated: str = ""
    part: int | None = None
    summary: str = ""
    content: str = ""


class SearchResult(StrictModel):
    value: list[SearchHit] = Field(default_factory=list)


class SaveFunctionalSpecRequest(StrictModel):
    file_name: str = Field(alias="fileName", min_length=5, max_length=220)
    file_content: str = Field(alias="fileContent", min_length=1, max_length=5_000_000)
    feature_name: str = Field(alias="featureName", min_length=1, max_length=500)
    team: Team

    @field_validator("file_name")
    @classmethod
    def validate_file_name(cls, value: str) -> str:
        if "/" in value or "\\" in value or ".." in value:
            raise ValueError("Il nome file non può contenere percorsi.")
        match = re.fullmatch(r"([A-Z0-9]+)-([^ /\\:*?\"<>|]{1,100})\.md", value)
        if not match or match.group(1) not in VALID_CUSTOMERS:
            raise ValueError("Il nome file deve essere <CLIENTE>-<CRID>.md con cliente canonico.")
        return value


class SaveFunctionalSpecResult(StrictModel):
    success: bool | None = None
    file_name: str | None = Field(default=None, alias="fileName")
    path: str | None = None
    error: str | None = Field(default=None, alias="errore")
    empty_response: bool = False


class FileExistsRequest(StrictModel):
    team: Team
    subfolder: str = Field(min_length=1, max_length=100)
    file_name: str = Field(alias="fileName", min_length=5, max_length=220)

    @field_validator("subfolder")
    @classmethod
    def validate_subfolder(cls, value: str) -> str:
        upper = value.upper()
        if upper == "TEMP":
            return "TEMP"
        if upper not in VALID_CUSTOMERS:
            raise ValueError("subfolder deve essere TEMP o un cliente canonico.")
        return upper

    @field_validator("file_name")
    @classmethod
    def validate_file_name(cls, value: str) -> str:
        SaveFunctionalSpecRequest.validate_file_name(value)
        return value


class FileExistsResult(StrictModel):
    exists: bool = Field(alias="esiste")
    path: str | None = None
    last_modified: str | None = Field(default=None, alias="lastModified")


class VerifiedSaveOutcome(StrictModel):
    status: Literal["verified", "not_verified", "uncertain"]
    file_name: str
    path: str | None = None
    path_source: Literal["verification", "write_response", "expected"] | None = None
    write_attempts: int = 0
    verification_attempts: int = 0
    detail: str | None = None

    @property
    def success(self) -> bool:
        return self.status == "verified"
