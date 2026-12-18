"""Pydantic schemas shared by the generator and the triage bot (also used as Claude's output format)."""
from __future__ import annotations

from typing import List, Literal

from pydantic import BaseModel, Field


# ---------- Test generation ----------
class TestCase(BaseModel):
    id: str = Field(description="Short id like TC-001")
    title: str
    type: Literal["positive", "negative", "edge", "boundary", "security", "accessibility"]
    priority: Literal["P1", "P2", "P3", "P4"]
    requirement_ref: str = Field(description="Which requirement/acceptance criterion this covers")
    preconditions: str
    steps: List[str]
    expected_result: str
    automatable: bool


class TestSuite(BaseModel):
    feature: str
    summary: str
    test_cases: List[TestCase]
    coverage_gaps: List[str] = Field(description="Ambiguities or missing requirements worth asking the PO about")


# ---------- Failure triage ----------
Category = Literal["product_bug", "flaky", "environment", "test_bug"]


class FailureTriage(BaseModel):
    test_id: str
    category: Category
    confidence: float = Field(description="0.0 to 1.0")
    reasoning: str
    root_cause_hint: str
    file_jira_ticket: bool = Field(description="True only for product bugs worth a ticket")
    jira_summary: str
    jira_description: str = Field(description="Steps to reproduce, expected vs actual, evidence")
    jira_priority: Literal["Highest", "High", "Medium", "Low"]
    suggested_action: str


class TriageResult(BaseModel):
    triages: List[FailureTriage]
    release_recommendation: str = Field(description="One or two sentences: ship / hold and why")


# ---------- Generated automation code ----------
class GeneratedTestFile(BaseModel):
    filename: str = Field(description="e.g. test_checkout_generated.py")
    code: str = Field(description="Complete, runnable pytest module")
    notes: str
