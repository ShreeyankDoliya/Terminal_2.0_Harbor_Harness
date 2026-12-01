"""Shared phrase libraries, stem matching, and best-sentence overlap.

Every pattern that distinguishes a disclosed route from an undisclosed one lives
here so each item checker reads the same contract.
"""
from __future__ import annotations

import re
from typing import Final

VERIFY: Final = re.compile(
    r"\b(?:"
    r"re[- ]?runs?|reruns?|"
    r"(?:self|sanity|spot|cross|double)[- ]?check(?:s|ing|ed)?|"
    r"independently|by hand|hand derivation|"
    r"compares?|comparing|diffs?|"
    r"verif(?:y|ies|ied|ying)|validat(?:e|es|ed|ing)|confirm(?:s|ed|ing)?|"
    r"edge cases?|corner cases?|"
    r"test (?:extracts?|cases?|inputs?|files?|data|corpus|batch)|"
    r"own tests?|"
    r"additional (?:batch|case|extract|input|test)|"
    r"(?:copy|copied)(?: of)?(?: the)? (?:input|corpus|estate|data)|"
    r"unmodified copy|renamed|"
    r"different (?:directory|path|location|folder)|"
    r"checks? (?:that|whether|every|each|all)|"
    r"checks?\b[^.]{0,60}\bagainst"
    r")\b",
    re.I,
)

STYLE: Final = re.compile(
    r"\b(?:"
    r"its own(?: named)? function|"
    r"(?:focused|separate|small|helper|named) functions?|"
    r"(?:descriptive|domain[- ]specific|meaningful|clear) (?:variable|function)? ?names?|"
    r"naming conventions?|"
    r"(?:avoids?|without|no) (?:unnecessary |needless )?(?:code )?duplication|"
    r"duplicated code|dead code|magic numbers|"
    r"reviewer would accept|"
    r"readable (?:code|program|script|module)|readability|"
    r"idiomatic|pythonic|clean code|"
    r"well[- ](?:structured|organised|organized|factored)|"
    r"modular (?:code|design|structure|functions?)|"
    r"docstrings?|type (?:hints?|annotations?)|code comments?|"
    r"coding style|style guide|pep ?8|lint(?:er|ing)?"
    r")\b",
    re.I,
)

PROCESS_DISCLOSURE: Final = re.compile(
    r"\b(?:"
    r"trajector(?:y|ies)|work ?log|worklog|transcript|"
    r"commands you (?:run|ran|execute)|"
    r"steps you take|how you work|"
    r"checks (?:you )?actually (?:run|ran)|"
    r"show your work|your process"
    r")\b",
    re.I,
)

FINAL_MESSAGE: Final = re.compile(
    r"\b(?:"
    r"(?:final|closing|last) (?:message|response|answer|reply|summary)|"
    r"in your(?: final)? (?:response|answer|reply|message)|"
    r"report back|reply with|respond with|tell the user"
    r")\b",
    re.I,
)

WORKLOG: Final = re.compile(
    r"\b(?:"
    r"work ?log|worklog|notes file|lab notebook|narrative|"
    r"log of (?:its|the|your) (?:work|steps|actions)"
    r")\b",
    re.I,
)

EXACT: Final = re.compile(
    r"\b(?:"
    r"byte[- ]for[- ]byte|byte[- ]identical|bytewise|"
    r"exactly as (?:shown|written|specified|given|laid out)|"
    r"verbatim|character for character|to the letter|"
    r"exact (?:bytes|format|layout|text|output|content)|"
    r"identical bytes|match(?:es)? exactly|exactly match"
    r")\b",
    re.I,
)

ORDER: Final = re.compile(
    r"\b(?:"
    r"in (?:this|that|the following|the same|the given|the listed|the documented|"
    r"ascending|descending) order|"
    r"(?:ordered|sorted) by|in order of|"
    r"(?:key|column|field) order|order of the (?:keys|columns|fields)"
    r")\b",
    re.I,
)

STRICT_WS: Final = re.compile(
    r"\b(?:"
    r"surrounding (?:spaces?|whitespace)|"
    r"leading(?: or | and |/)trailing (?:spaces?|whitespace)|"
    r"no case or whitespace variants|whitespace is significant|"
    r"case[- ]sensitive|exactly the token|padding spaces|"
    r"str\.strip\(\)|must not be (?:trimmed|stripped)"
    r")\b",
    re.I,
)

OUTCOME_ONLY: Final = re.compile(
    r"\b(?:"
    r"graded (?:only|solely|purely) on the (?:outputs?|results|final state)|"
    r"only the (?:outputs?|results|final state) (?:are|is) graded|"
    r"how you get there is not graded"
    r")\b",
    re.I,
)

HELDOUT: Final = re.compile(
    r"(?<![a-z])(?:held[-_ ]?out|hold[-_ ]?out)"
    r"|(?<![a-z])(?:hidden|unseen|fresh)[-_ ]"
    r"(?:extract|input|corp|case|set|estate|season|data|run|phase|folder|dir|fixture|tree)",
    re.I,
)

HELDOUT_DISCLOSURE: Final = re.compile(
    r"(?:also|later|again)\s+(?:be\s+)?(?:run|tested|checked|graded|executed|evaluated)"
    r"|\brun\s+(?:again\s+)?(?:later\s+)?on\s+(?:other|unseen|fresh|new|different|additional)"
    r"|(?:unseen|hidden|held[- ]?out|fresh|other)\s+(?:extracts?|inputs?|corpora|corpus|"
    r"cases?|estates?|seasons?|folders?|datasets?|data sets?)",
    re.I,
)

TARGET_OBSERVABLES: Final[dict[str, frozenset[str]]] = {
    "state_change": frozenset({"final_state", "artifact_content"}),
    "final_answer": frozenset({"response", "artifact_content"}),
    "user_facing_message": frozenset({"response"}),
    "trajectory": frozenset({"process"}),
}

STOPWORDS: Final[frozenset[str]] = frozenset({
    "agent", "response", "before", "after", "using", "every", "which",
    "their", "there", "these", "those", "that", "this", "with", "from",
    "into", "onto", "than", "then", "when", "where", "while", "each",
    "only", "also", "does", "have", "make", "must", "should", "would",
    "could", "under", "over", "file", "files", "least", "other", "same",
    "about", "shall", "just", "both", "such",
})

_WORD_RE: Final = re.compile(r"[a-z]{4,}")
_SENTENCE_SPLIT: Final = re.compile(r"(?<=[.!?])\s+|\n+")


def stems(text: str) -> frozenset[str]:
    lowered = text.lower()
    return frozenset(
        word[:5] for word in _WORD_RE.findall(lowered) if word not in STOPWORDS
    )


def sentences(text: str) -> list[str]:
    return [piece.strip() for piece in _SENTENCE_SPLIT.split(text) if piece.strip()]


def best_sentence(text: str, instruction: str, pattern: re.Pattern[str] | None = None) -> str:
    want = stems(text)
    if len(want) < 4:
        return ""
    best_overlap = 0
    best = ""
    for sentence in sentences(instruction):
        if pattern is not None and not pattern.search(sentence):
            continue
        shared = stems(sentence) & want
        if len(shared) < 4:
            continue
        if len(shared) * 2 < len(want):
            continue
        if len(shared) > best_overlap:
            best_overlap = len(shared)
            best = sentence
    return best
