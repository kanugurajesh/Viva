"""Shared data shapes. Everything that crosses a boundary is validated against one of these."""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

HUB = "viva-hub"
HexKey = Field(pattern=r"^[0-9a-f]{64}$")
HexSignature = Field(pattern=r"^[0-9a-f]{128}$")


class Skill(StrEnum):
    """What an agent can do."""

    DIAGNOSE_CLASS = "diagnose_class"
    WRITE_QUIZ = "write_quiz"
    CHECK_QUIZ = "check_quiz"


class Permission(StrEnum):
    """What an agent is allowed to do."""

    READ_CLASS_RESULTS = "read_class_results"
    HIRE_AGENTS = "hire_agents"
    DO_JOBS = "do_jobs"


class Profile(BaseModel):
    """An agent's public card. The shape follows the A2A Agent Card idea, not its full spec."""

    model_config = ConfigDict(extra="forbid")

    public_key: str = HexKey
    # Plain ASCII only: look-alike letters from other alphabets are a classic disguise.
    name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9 -]{1,38}$")
    description: str = Field(max_length=300)
    skills: list[Skill] = Field(description="Empty for people who only post tasks")
    permissions: list[Permission]
    owner_name: str = Field(min_length=1, max_length=60)
    owner_key: str = HexKey
    version: int = Field(ge=1)


class SignedProfile(BaseModel):
    """A profile its owner has vouched for. Changing any field breaks the signature."""

    model_config = ConfigDict(extra="forbid")

    profile: Profile
    owner_signature: str = HexSignature


class Message(BaseModel):
    """The only way an agent can act on the network."""

    model_config = ConfigDict(extra="forbid")

    sender: str = Field(max_length=64)
    public_key: str = HexKey
    recipient: str = Field(max_length=64)
    action: str = Field(max_length=40)
    body: dict[str, Any] = {}
    why: str = Field(default="", max_length=500, description="The agent's reason, for people")
    sent_at: int = Field(description="Milliseconds since 1970")
    nonce: str = Field(min_length=16, max_length=64, description="Random, used once")
    signature: str = HexSignature

    def signed_part(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude={"signature"})


class Misconception(StrEnum):
    """Mistakes a class can make. `referee.py` defines the wrong method behind each one."""

    ADDS_DENOMINATORS = "adds_denominators"
    SKIPS_COMMON_DENOMINATOR = "skips_common_denominator"
    KEEPS_DENOMINATOR_WHEN_MULTIPLYING = "keeps_denominator_when_multiplying"
    DIVIDES_WITHOUT_FLIPPING = "divides_without_flipping"
    FLIPS_FIRST_FRACTION = "flips_first_fraction"


class Question(BaseModel):
    """One quiz question. `expression` lets the referee recompute the answer exactly."""

    text: str = Field(description="The question as a student reads it")
    expression: str = Field(description="The same calculation, for example '1/4 + 2/4'")
    answer: str = Field(description="The correct answer as a fraction in lowest terms")


class Quiz(BaseModel):
    title: str
    questions: list[Question] = Field(min_length=1, max_length=20)


class StudentAnswer(BaseModel):
    student: str
    expression: str
    answer: str


# What each kind of job asks for (its brief) and what it must hand in (its output)


class DiagnoseBrief(BaseModel):
    goal: str = Field(max_length=300)
    question_count: int = Field(default=5, ge=1, le=20)
    wants_quiz: bool = True


class Diagnosis(BaseModel):
    misconception: Misconception
    summary: str = Field(max_length=600)
    quiz_job: str | None = None


class QuizBrief(BaseModel):
    misconception: Misconception
    question_count: int = Field(default=5, ge=1, le=20)


class CheckBrief(BaseModel):
    """Written by the hub. The author's answers are left out, so the check is blind."""

    misconception: Misconception
    questions: list[str]


class CheckReport(BaseModel):
    answers: list[str] = Field(description="The checker's own answer to each question")
    off_target: list[int] = Field(
        default=[], description="Numbers of questions that would not reveal the mistake"
    )
    unclear: list[int] = Field(
        default=[], description="Numbers of questions whose story is confusing or makes no sense"
    )
