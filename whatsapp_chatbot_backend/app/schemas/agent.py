from typing import Any, Literal, Self

from pydantic import BaseModel, Field, model_validator


class ModelDecision(BaseModel):
    """The JSON the Domo model must return: call a tool, or give the final answer."""

    action: Literal["tool", "answer"]
    tool: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    answer: str | None = None

    @model_validator(mode="after")
    def check_fields_match_action(self) -> Self:
        if self.action == "tool" and not self.tool:
            raise ValueError("action 'tool' needs a tool name")
        if self.action == "answer" and not self.answer:
            raise ValueError("action 'answer' needs an answer")
        return self


class ToolSpec(BaseModel):
    """A tool the model is allowed to use in this request."""

    name: str
    description: str
    input_schema: dict[str, Any] = Field(default_factory=dict)
    source: Literal["local", "mcp"]
