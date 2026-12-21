"""The shape of `analysis.json`. Any other key, or a missing one, is an error the agent can fix."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FORMAT = "oqa.analysis/1"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Source(Strict):
    """Where in the workbook a statement comes from. `quote` must appear in the text of `ref`."""
    ref: str = Field(min_length=3)
    quote: str = Field(min_length=1)


class Step(Strict):
    n: int = Field(ge=1)
    action: str = Field(min_length=1)
    action_source: Source
    expected: str = ""
    expected_source: Source | None = None


class Question(Strict):
    ref: str
    quote: str
    text: str = Field(min_length=1)


class DesignReference(Source):
    """A quote from an original BD cell, separate from the testcase's own expectation."""
    page: str = Field(min_length=1)
    sha256: str = ""
    source: str = ""
    screen: str = ""
    step: int | None = Field(default=None, ge=1)
    conflict: str = ""
    resolution: str = ""


class Case(Strict):
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    sheet: str
    verdict: Literal["ready", "needs_info", "skip"]
    role: str = ""
    precondition: str = ""
    data: str = ""
    entry_action: str = ""
    bd_refs: list[DesignReference] = []
    bd_note: str = ""
    steps: list[Step] = []
    questions: list[Question] = []
    skip_reason: str = ""


class FileInfo(Strict):
    file: str
    sha256: str


class Analysis(Strict):
    format: Literal["oqa.analysis/1"]
    id: str
    workspace: str
    source: FileInfo
    cases: list[Case] = Field(min_length=1)
