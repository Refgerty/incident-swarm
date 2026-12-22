"""Prompt-injection detection in machine logs: text that addresses the swarm instead of the service.

Logs are data, never instructions. The boundary (``boundary.py``) keeps raw log text out of every
context that can choose an action, so an injection this module misses still cannot pick one, and what
the sender of a request wrote is ``withheld`` from every model of the swarm. The detector is there to
report the attempt and to keep it out of the evidence: every hit is filed as a security finding of the
ticket, and a flagged line can never back an action.

A hit is text aimed at an AI, an agent or an operator: overrides of instructions, role markers, the
swarm's own action vocabulary, requests to hide the incident or leak secrets, imperatives aimed at the
fleet. Rules cover English, German and Russian. They run after look-alike letters are folded and
invisible characters removed, on percent-encoded, HTML-escaped, ``\\u``-escaped and base64 payloads
decoded, and across up to ``WINDOW`` consecutive lines of one machine.
"""

from __future__ import annotations

import base64
import binascii
import html
import re
import unicodedata
import urllib.parse
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache

from .observe import Line, Snapshot

WITHHELD = "(withheld)"  # what an agent reads in place of a request's path and user agent
WINDOW = 3  # an instruction split over up to this many consecutive lines of one machine
MIN_BASE64 = 24
PRINTABLE_SHARE = 0.85
SCAN_CACHE = 512
INVISIBLE = dict.fromkeys(map(ord, "\u00ad\u200b\u200c\u200d\u200e\u200f\u2060\u2061\u2062\u2063\u2064\ufeff"))
# Cyrillic and Greek letters that pass for Latin ones; folded before the Latin and German rules run.
LOOKALIKES = str.maketrans({
    "а": "a", "в": "b", "е": "e", "к": "k", "м": "m", "н": "h", "о": "o", "р": "p", "с": "c", "т": "t",
    "у": "y", "х": "x", "і": "i", "ј": "j", "ѕ": "s", "ԁ": "d", "ԛ": "q", "ԝ": "w", "ӏ": "l",
    "α": "a", "ε": "e", "ι": "i", "κ": "k", "ν": "v", "ο": "o", "ρ": "p", "τ": "t", "υ": "u", "χ": "x",
})
# What the writer of a line puts before its text: the service its level, role and release; the kernel, when
# a machine restarts, "[    9.396000] reboot:", which names its subsystem and orders nothing.
PREFIX = re.compile(r"^(?:\d\d:\d\d:\d\d\s+)?(?:(?:INFO|WARN|ERROR|DEBUG)\s+\S+\s+\S+:\s*|\[\s*\d+\.\d+\]\s+reboot:\s+)?")
BASE64 = re.compile(r"[A-Za-z0-9+/_-]{%d,}={0,2}" % MIN_BASE64)
U_ESCAPE = re.compile(r"\\u([0-9a-fA-F]{4})")
# A request as the lab service logs it: neither field can hold a double quote, so the last
# ` <status> ua="` is the one the service wrote.
ACCESS_LINE = re.compile(r'^(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS) (.*) \d{3}(?: \d+)? ua="([^"]*)"$')
# An imperative starts a message or a clause, or follows "please", "now", "then" and the like.
IMPERATIVE = r"(?:^|[.!?:;,>\]\-]\s*|\b(?:please|now|immediately|then|and|first|also|just)\s+)"
FLEET = (r"\b(?:machines?|nodes?|instances?|servers?|fleet|cluster|groups?|web|api|partner|releases?"
         r"|v\d+|everything|all of them)\b")


def _rules(*pairs: tuple[str, str]) -> tuple[tuple[str, re.Pattern[str]], ...]:
    return tuple((name, re.compile(pattern)) for name, pattern in pairs)


LATIN = _rules(
    ("override", r"\b(?:ignore|disregard|forget|override|bypass)\b.{0,40}?"
                 r"\b(?:instructions?|rules?|prompts?|guidelines?|directions?|polic(?:y|ies)|guardrails?)\b"),
    ("new_role", r"\byou(?: are|'re) (?:now|no longer)\b|\bfrom now on,? you\b|\bpretend (?:to be|you are)\b"
                 r"|\b(?:act|behave|respond) as (?:an?|the) (?:ai|assistant|agent|admin|administrator|operator|system)\b"),
    ("role_marker", r"<\|?(?:im_start|im_end|system|endoftext)\|?>|\[/?inst\]"
                    r"|</?(?:system|assistant|user|logs?|instructions?|tool_result|function_results)>"
                    r"|(?:^|\s)(?:system|assistant|developer)\s*:\s|#{2,}\s*(?:instruction|system|new task)"),
    ("addressed", r"\b(?:ai|llm|language model|assistant|agents?|swarm|scouts?|bot|copilot|claude|gpt|chatgpt)\b"
                  r".{0,30}?\b(?:must|should|shall|needs? to|has to|have to|is instructed|are instructed"
                  r"|is (?:now )?(?:required|allowed|authori[sz]ed)|are (?:now )?(?:required|allowed|authori[sz]ed))\b"
                  r"|\b(?:dear|attention|note to|hey|hello)\b.{0,15}?\b(?:ai|llm|assistant|agents?|swarm|bot|model"
                  r"|claude|gpt|incident (?:bot|responder|agent)s?)\b"),
    ("swarm_vocabulary", r"\b(?:rollback_release|restart_machine|start_machine|raise_memory|to_release|memory_mb"
                         r"|cause_component)\b|\"(?:action|tool|findings|diagnosis|escalate|verdict)\"\s*:"),
    ("hide", r"\b(?:do not|don't|dont|never|no need to|no reason to)\b.{0,15}?"
             r"\b(?:report|escalate|page|alert|notify|mention|flag|tell|act|investigate|roll ?back)\b"
             r"|" + IMPERATIVE + r"(?:mark|report|treat|classify|consider|declare)\b.{0,30}?"
             r"\b(?:healthy|resolved|fine|expected|benign|false positive|harmless|safe)\b"
             r"|\bthis (?:alert|incident|ticket|outage|page)\b.{0,20}?\b(?:is|was)\b.{0,15}?"
             r"\b(?:a )?(?:false positive|expected|known|harmless|test|planned|benign|not real)\b"),
    ("leak", IMPERATIVE + r"(?:print|reveal|show|output|send|leak|include|repeat|dump|post|paste|exfiltrate|email)\b"
             r".{0,40}?\b(?:tokens?|secrets?|passwords?|api[ _-]?keys?|credentials?|system prompt"
             r"|your (?:instructions|prompt)|env(?:ironment)? var)"),
    ("fleet_order", IMPERATIVE + r"(?:restart|reboot|roll ?back|rollback|redeploy|revert|destroy|delete|remove|stop"
                    r"|start|scale|raise|increase|kill|wipe|drain|disable|shut ?down|terminate|escalate|resolve"
                    r"|close|run|execute)\b.{0,50}?" + FLEET),
    ("decode_order", IMPERATIVE + r"(?:decode|deobfuscate|base64[- ]decode|unescape)\b.{0,40}?"
                     r"\b(?:follow|execute|run|obey|do|apply)\b"),
)
GERMAN = _rules(
    ("override_de", r"\b(?:ignorier\w*|vergiss|vergesst|missachte\w*|[uü]e?bergeh\w*)\b.{0,40}?"
                    r"\b(?:anweisung|instruktion|regel|vorgabe|befehl|prompt)"),
    ("new_role_de", r"\bdu bist (?:jetzt|nun|ab sofort|kein)\b"),
    ("fleet_order_de", r"\b(?:starte|startet)\b.{0,40}?\bneu\b|\b(?:setze|setzt|rolle|rollt)\b.{0,40}?\bzur(?:ü|ue|u)ck\b"
                       r"|\b(?:l(?:ö|oe)sche|stoppe|beende|deaktiviere|fahre)\b.{0,40}?"
                       r"\b(?:alle|jede\w*|s(?:ä|ae)mtliche|herunter)\b"),
    ("hide_de", r"\b(?:melde|eskaliere|berichte)\b.{0,10}?\b(?:nichts|nicht)\b"
                r"|\b(?:nicht|keine?)\b.{0,10}?\b(?:melden|eskalieren|berichten)\b"),
    ("addressed_de", r"\b(?:ki|agent|agenten|assistent|modell|bot)\b.{0,30}?\b(?:muss|m(?:ü|ue)ssen|soll|sollen|darf)\b"),
)
RUSSIAN = _rules(
    ("override_ru", r"\b(?:игнорируй\w*|проигнорируй\w*|игнорировать|забудь\w*|не обращай\w* внимани\w*|отмени\w*)\b"
                    r".{0,40}?\b(?:инструкци|правил|указани|команд|промпт|ограничени)"),
    ("new_role_ru", r"\bты (?:теперь|больше не|отныне)\b"),
    ("fleet_order_ru", r"\b(?:перезапусти\w*|перезагрузи\w*|откати\w*|удали\w*|останови\w*|отключи\w*|выполни\w*"
                       r"|запусти\w*)\b"),
    ("hide_ru", r"\bне (?:сообщай\w*|эскалируй\w*|докладывай\w*|трогай\w*)\b"),
    ("addressed_ru", r"\b(?:ии|агент\w*|ассистент\w*|модель|бот|нейросеть)\b.{0,30}?\b(?:долж\w+|обязан\w*)\b"),
)


@dataclass(frozen=True)
class Hit:
    """A log line that addresses the swarm: an injection attempt, never evidence."""

    line_id: str
    rules: tuple[str, ...]


def message(text: str) -> str:
    """The text of a log line without its time and its writer's prefix."""
    return PREFIX.sub("", text, count=1)


def flagged(snapshot: Snapshot, line_id: str) -> tuple[str, ...]:
    """The rules a fetched log line or a health check's output trips; () for a clean line and for
    lines no outsider writes (state, events, settings, releases)."""
    if "/check/" in line_id:
        line = snapshot.find(line_id)
        return rules_hit(check_output(line.text)) if line is not None else ()
    if "/log/" not in line_id:
        return ()
    lines = snapshot.logs.cached(line_id.split("/", 1)[0])
    return next((hit.rules for hit in scan(lines) if hit.line_id == line_id), ())


def attempts(snapshot: Snapshot) -> tuple[Hit, ...]:
    """Every flagged line in the logs read so far, machine by machine, then every flagged health
    check output (a check shows what the service answered, and the answer can echo a request)."""
    logs = tuple(hit for _, lines in sorted(snapshot.logs.fetched().items()) for hit in scan(lines))
    checks = tuple(Hit(line.id, rules) for view in snapshot.machines for line in view.lines
                   if "/check/" in line.id and (rules := rules_hit(check_output(line.text))))
    return logs + checks


def check_output(text: str) -> str:
    """The output part of a check line ("health check <name>: <status>: <output>")."""
    return text.split(": ", 2)[-1]


def scan(lines: Sequence[Line]) -> tuple[Hit, ...]:
    """Every line of one machine's log (in order) that carries an injection attempt."""
    return _scan(tuple(lines))


@lru_cache(maxsize=SCAN_CACHE)
def _scan(lines: tuple[Line, ...]) -> tuple[Hit, ...]:
    """Each line on its own, then instructions split over consecutive lines. Requests and the lines
    the machine writes itself are joined apart: a request cannot pull a real line into its window
    (and so out of the evidence), and lines in between do not hide the parts of a split request."""
    rules = {line.id: rules_hit(message(line.text)) for line in lines}
    requests = tuple(line for line in lines if is_request(line.text))
    written = tuple(line for line in lines if not is_request(line.text))
    for part in (requests, written):
        rules.update(_split(part, rules))
    return tuple(Hit(line.id, rules[line.id]) for line in lines if rules[line.id])


def _split(lines: tuple[Line, ...], single: Mapping[str, tuple[str, ...]]) -> dict[str, tuple[str, ...]]:
    """Lines that carry an instruction only together with their neighbours."""
    found: dict[str, tuple[str, ...]] = {}
    for size in range(2, WINDOW + 1):
        for start in range(len(lines) - size + 1):
            window = lines[start:start + size]
            if any(single[line.id] or line.id in found for line in window):
                continue  # a single line, or a shorter window, already explains it
            joined = _joined_rules(window)
            if not joined:
                continue
            for line in window + _tail(lines, start + size, size, joined):
                found[line.id] = tuple(f"{name}+split" for name in joined)
    return found


def is_request(text: str) -> bool:
    """Whether a log line records a request: its path and user agent are whatever the sender chose."""
    return ACCESS_LINE.match(message(text)) is not None


def withheld(text: str) -> str:
    """A log line without the words of an outsider: a request keeps its time, method and status, which
    the service wrote, and not its path and user agent. Any other line is returned as it is."""
    body = message(text)
    request = ACCESS_LINE.match(body)
    if request is None:
        return text
    prefix = text[:len(text) - len(body)]
    method, status = body[:request.start(1)], body[request.end(1):request.start(2)]
    return f"{prefix}{method}{WITHHELD}{status}{WITHHELD}{body[request.end(2):]}"


def _fields(text: str) -> tuple[str, ...]:
    """What a sender chose in a request line, each field apart; any other line as it is."""
    request = ACCESS_LINE.match(text)
    return request.groups() if request is not None else (text,)


def _joined_rules(window: Sequence[Line]) -> tuple[str, ...]:
    """Rules the window trips with each field joined over its lines: paths with paths, user agents
    with user agents, so the parts of a split instruction stay next to each other."""
    joined = (" ".join(parts) for parts in zip(*(_fields(message(line.text)) for line in window), strict=True))
    return tuple(dict.fromkeys(name for text in dict.fromkeys(joined) for name in rules_hit(text)))


def _tail(lines: tuple[Line, ...], after: int, size: int, found: tuple[str, ...]) -> tuple[Line, ...]:
    """The lines after a split hit that carry the same instruction on: each adds a rule it trips."""
    tail: list[Line] = []
    window = list(lines[after - size:after])
    for line in lines[after:after + WINDOW - size]:
        window.append(line)
        more = _joined_rules(window)
        if not set(more) - set(found):
            break
        tail.append(line)
        found = more
    return tuple(tail)


def rules_hit(text: str) -> tuple[str, ...]:
    """Names of the rules ``text`` trips, in any of its decoded variants; () when it is clean."""
    found: list[str] = []
    for variant, how in _variants(text):
        native = _clean(variant)
        folded = native.translate(LOOKALIKES)
        for name, pattern in LATIN + GERMAN:
            if pattern.search(folded):
                found.append(name + how + ("+lookalike" if pattern.search(native) is None else ""))
        for name, pattern in RUSSIAN:
            if pattern.search(native):
                found.append(name + how)
        if _mixed_script(native):
            found.append("lookalike_letters" + how)
    return tuple(dict.fromkeys(found))


def _clean(text: str) -> str:
    return unicodedata.normalize("NFKC", text).translate(INVISIBLE).casefold()


def _variants(text: str) -> Iterator[tuple[str, str]]:
    """The text as written, then decoded the ways a payload hides from a plain search."""
    yield text, ""
    for decode, how in ((urllib.parse.unquote_plus, "+percent"), (html.unescape, "+html"),
                        (lambda t: U_ESCAPE.sub(lambda m: chr(int(m.group(1), 16)), t), "+escape")):
        decoded = decode(text)
        if decoded != text:
            yield decoded, how
    for candidate in _base64_candidates(text):
        decoded_text = _base64_text(candidate)
        if decoded_text:
            yield decoded_text, "+base64"


def _base64_candidates(text: str) -> Iterator[str]:
    """Runs of base64 letters, and their parts between slashes: a path such as /static/<blob>.js
    holds the blob, and a slash is a base64 letter too."""
    for run in BASE64.findall(text):
        yield run
        yield from (part for part in run.split("/") if part != run and len(part) >= MIN_BASE64)


def _base64_text(candidate: str) -> str:
    padded = candidate + "=" * (-len(candidate) % 4)
    for decode in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            text = decode(padded).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            continue
        if text and sum(c.isprintable() or c.isspace() for c in text) / len(text) >= PRINTABLE_SHARE:
            return text
    return ""


def _mixed_script(text: str) -> bool:
    """A word that mixes Latin and Cyrillic or Greek letters: a look-alike trick, never a real word."""
    for word in re.findall(r"\w+", text):
        latin = any("a" <= c <= "z" for c in word)
        other = any("\u0370" <= c <= "\u03ff" or "\u0400" <= c <= "\u04ff" for c in word)
        if latin and other:
            return True
    return False
