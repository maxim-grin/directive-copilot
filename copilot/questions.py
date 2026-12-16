"""What counts as a question the app accepts."""

from typing import Annotated

from pydantic import StringConstraints

# Postgres refuses a NUL in text, which would surface as a 500.
NO_NUL = r"^[^\x00]*$"

MIN_QUESTION, MAX_QUESTION = 10, 500

Question = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=MIN_QUESTION,
        max_length=MAX_QUESTION,
        pattern=NO_NUL,
    ),
]
