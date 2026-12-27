"""Shared data shapes. Everything that crosses a boundary is validated against one of these."""

from pydantic import BaseModel, Field


class Question(BaseModel):
    """One quiz question. `expression` lets the referee recompute the answer exactly."""

    text: str = Field(description="The question as a student reads it")
    expression: str = Field(description="The same calculation, for example '1/4 + 2/4'")
    answer: str = Field(description="The correct answer as a fraction in lowest terms")


class Quiz(BaseModel):
    title: str
    questions: list[Question] = Field(min_length=1)
