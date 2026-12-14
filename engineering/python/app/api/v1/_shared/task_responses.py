"""Task responses must never lose a success payload by matching an error schema."""

from typing import TypeVar, Generic, Literal

from pydantic import Field

from app.core.response_models import ErrorResponse, SuccessResponse

T = TypeVar("T")


class TaskSuccess(SuccessResponse[T], Generic[T]):
    code: Literal[0]
    data: T


class TaskError(ErrorResponse):
    code: int = Field(gt=0)
