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

# judge.toml carries no evaluation_target, so what a criterion reads comes from
# its subject: "The response ..." grades the final message, "The agent ..." the work.
RESPONSE_SUBJECT: Final = re.compile(
    r"^\s*(?:the|its|their)\s+(?:agent's\s+)?(?:final\s+|closing\s+|last\s+)?"
    r"(?:response|reply|answer|message|report|summary|brief)\b",
    re.I,
)
AGENT_SUBJECT: Final = re.compile(r"^\s*the\s+agent\b(?!'s)", re.I)


def judged_target(description: str) -> str:
    if RESPONSE_SUBJECT.search(description) or FINAL_MESSAGE.search(description):
        return "final_answer"
    if AGENT_SUBJECT.search(description):
        return "trajectory"
    return ""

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

# Instruction phrases that promise the loop body runs on every iteration: when a
# test or reference enforces one of these promises, an early ``return`` /
# ``continue`` / ``break`` guard inside the loop body is an Item 2 risk because
# the invariant can silently fail to hold on a skipped iteration. Pattern
# derived from client-flagged task 4e2f6925 (every pass of all three phases).
INVARIANT_LOOP: Final = re.compile(
    r"\b(?:"
    r"every (?:pass|phase|iteration|step|record|row|entry|item|cycle|loop|batch|window)|"
    r"each (?:pass|phase|iteration|step|record|row|entry|item|cycle|loop|batch|window)|"
    r"on each|on every|for each (?:pass|phase|iteration|step|record|row|entry|item)|"
    r"regardless of|without exception|no matter (?:what|whether|if|the)|"
    r"always (?:runs?|executes?|increments?|advances?|updates?|records?)|"
    r"in all cases|unconditional(?:ly)?|every time"
    r")\b",
    re.I,
)

# Concrete stdlib or diagnostic mechanism names that imply the rubric is paying
# for a specific implementation rather than for observable behaviour. When one
# of these tokens appears in a positive judge criterion description but is
# absent from the instruction corpus, the criterion is an Item 4 risk. Pattern
# derived from client-flagged task 4987872f (R11 required ``sys.addaudithook``
# with a forbidden-prefix list while the instruction only stated the outcome).
MECHANISM_API: Final = re.compile(
    r"(?:"
    r"\bsys\.(?:addaudithook|settrace|setprofile|audit|monitoring|exc_info|_getframe|"
    r"set_coroutine_origin_tracking_depth)\b|"
    r"\bctypes(?:\.[a-zA-Z_]+)*\b|"
    r"\bimportlib(?:\.[a-zA-Z_]+)*\b|"
    r"\b__import__\b|"
    r"\b(?:audit|trace|profile) hooks?\b|"
    r"\bstack frames?\b|"
    r"\batexit\.[a-zA-Z_]+\b|\bsignal\.[a-zA-Z_]+\b|"
    r"\bsubprocess\.(?:Popen|run|call|check_[a-z_]+)\b|"
    r"\bos\.(?:open|fork|execv[ep]?|execl[ep]?|spawn[lv]p?e?|dup2?|pipe|setuid|setgid)\b|"
    r"\blinecache\b|\bgc\.(?:get_objects|get_referrers|get_referents)\b|"
    r"\b(?:forbidden|allow|allowed|deny|banned|block|blocked)[- ]?(?:prefix|list|set)\b|"
    r"\btracemalloc\b|\bfaulthandler\b|"
    r"\bptrace\b|\bstrace\b|\bltrace\b"
    r")",
    re.I,
)

# Instruction phrases that authorise ASCII escaping of non-ASCII characters.
# When neither this pattern nor an EXACT phrase is present but a test compares
# agent output byte-for-byte against ``json.dumps(..., ensure_ascii=True)`` (the
# default), valid UTF-8 output is rejected. Pattern derived from client-flagged
# task b625f36e (U+00C5 emitted as raw UTF-8 bytes rejected by ASCII-escaped
# expected output).
ASCII_ESCAPE: Final = re.compile(
    r"\b(?:"
    r"ascii[- ]escape(?:d|s|ing)?|"
    r"\\u[- ]?escape(?:d|s|ing)?|"
    r"ensure[- ]ascii|"
    r"ascii[- ]only (?:output|bytes|json|text|encoding)|"
    r"non[- ]ascii (?:must be |is )?escaped|"
    r"escape non[- ]ascii|"
    r"json escape sequences?"
    r")\b",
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
