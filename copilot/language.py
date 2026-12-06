"""Tell whether a question is written in a language other than English."""

import logging
import re

from fast_langdetect.infer import LangDetectConfig, LangDetector

logger = logging.getLogger(__name__)

# Below this the detector is guessing, and a refused English question costs
# more than a foreign one let through.
_REFUSAL_SCORE = 0.7

# One or two Latin-script words score high as some other language ("how much?"
# es 0.99, "define SCVF" fr 0.90), so they are never refused. Latin script ends
# below U+0250; other scripts say enough at any length.
_MIN_LATIN_WORDS = 3
_LATIN_END = "\u0250"
_WORD = re.compile(r"[^\W\d_]+")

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
        text = _DIGIT_TOKENS.sub(" ", question)
        if len(_WORD.findall(text)) < _MIN_LATIN_WORDS and all(
            char < _LATIN_END for char in text
        ):
            return False
        top = _detector.detect(text)[0]
        return bool(top["lang"] != "en" and top["score"] >= _REFUSAL_SCORE)
    except Exception as exc:
        # Type only: the message can echo the question.
        logger.warning("language check failed: %s", type(exc).__name__)
        return False
