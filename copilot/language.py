"""Tell whether a question is written in a language other than English."""

import logging
import re

from fast_langdetect.infer import LangDetectConfig, LangDetector

logger = logging.getLogger(__name__)

# Below this the detector is guessing, and a refused English question costs
# more than a foreign one let through.
_REFUSAL_SCORE = 0.5

# Directive numbers, sections and units ("e3", "H₂S", "m³") belong to no
# language and skew the score of a short question.
_DIGIT_TOKENS = re.compile(r"[A-Za-z0-9₀-₉²³]*[0-9₀-₉²³][A-Za-z0-9₀-₉²³]*")

# "lite" is the model bundled in the package, so nothing is downloaded. The
# default input limit of 80 characters would judge only the start.
_detector = LangDetector(LangDetectConfig(model="lite", max_input_length=None))


def is_foreign(question: str) -> bool:
    """Return True if the question should be refused as not English.

    Never raises: if detection fails the question is let through.
    """
    try:
        top = _detector.detect(_DIGIT_TOKENS.sub(" ", question))[0]
        return bool(top["lang"] != "en" and top["score"] >= _REFUSAL_SCORE)
    except Exception as exc:
        # Type only: the message can echo the question.
        logger.warning("language check failed: %s", type(exc).__name__)
        return False
