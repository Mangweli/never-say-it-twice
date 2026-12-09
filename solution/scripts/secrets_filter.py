"""Secret filter for never-say-it-twice.

Every piece of text that is kept between sessions goes through `mask` first
(see `persist` in nsit.py). Anything that looks like a secret is replaced by
MASK. It works on plain strings, never on serialised JSON (nsit.persist masks the
objects first and serialises afterwards).

Keyword rule: once a secret keyword and its separator are found (password=, token:,
"the secret is", --password ...), everything after it to the end of the line is masked,
unless it is clearly code (a constant, a type name, an environment lookup).
"""
import fnmatch
import math
import os
import re

MASK = "[secret removed]"

# a whole block, or from the header to the end of the text when there is no END marker
_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----.*?"
    r"(?:-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|\Z)", re.DOTALL)

# the password part runs to the LAST "@" before the next "/", whitespace or the end
_URL_CREDS = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://)[^\s/:@\"'\\]*:[^\s/\"'\\]+@")

# Only spaces and tabs are allowed inside the patterns below, never a newline, so a
# match can never run from one line into the next (only the private key block does).
_BEARER = re.compile(r"Bearer[ \t]+[A-Za-z0-9\-._~+/]{8,}=*", re.IGNORECASE)

_L = r"(?<![A-Za-z0-9])"  # left guard for prefixes that start with a letter
_TOKEN_PREFIXES = [
    re.compile(_L + r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(_L + r"(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{10,}"),
    re.compile(r"\b(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bnpm_[A-Za-z0-9]{30,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[abposr]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*"),
    re.compile(_L + r"glpat-[A-Za-z0-9_\-]{16,}"),
    re.compile(_L + r"hf_[A-Za-z0-9]{30,}"),
    re.compile(_L + r"SG\.[A-Za-z0-9_\-]{16,}\.[A-Za-z0-9_\-]{16,}"),
]

# Authorization: Basic/Token/Bearer VALUE -> keep the prefix, mask the value
_AUTH_HEADER = re.compile(
    r"(authorization[ \t]*:[ \t]*(?:token|bearer|basic)[ \t]+)[A-Za-z0-9\-._~+/]{4,}=*",
    re.IGNORECASE)

_KEYWORDS = (
    r"password|passwd|pwd|passphrase|secret|client[_-]?secret|token|access[_-]?token|"
    r"auth[_-]?token|api[_-]?key|apikey|access[_-]?key|secret[_-]?key|private[_-]?key"
)
_KEY_WORD = r"[A-Za-z0-9_]*(?:" + _KEYWORDS + r")[A-Za-z0-9_]*"
# short words only as a whole word (or after an underscore prefix): not "passed", "author"
_KEY_SHORT = r"(?:[A-Za-z0-9]+_)*(?:pass|pw|auth|credentials)"

_QUOTED = r"\\?(?P<q>[\"'])(?P<qv>[^\"'\\\n]{%s})\\?(?P=q)"
_BARE_Q = r"\\?[\"']?"
_REST = r"(?P<rest>[^\r\n]*)"

_ASSIGNMENT = re.compile(
    r"\b(?:" + _KEY_WORD + r"|" + _KEY_SHORT + r"\b)(?:\\?[\"'])?[ \t]*[:=\uff1d\uff1a][ \t]*" + _REST,
    re.IGNORECASE)

_PHRASE = re.compile(
    r"\b(?:password|passphrase|api key|api-key|token|secret)[ \t]+(?:is:?|was|=|\uff1d)"
    r"(?:[ \t]+|(?=[\r\n]|\Z))" + _REST,
    re.IGNORECASE)

_CLI_FLAG = re.compile(
    r"(?<![A-Za-z0-9-])--(?:[A-Za-z0-9-]*(?:password|passwd|secret|token|api-key|apikey|"
    r"access-key|secret-key)|pass)[ \t=]+(?!-)" + _REST,
    re.IGNORECASE)

# curl -u user:pass, -uuser:pass, --user user:pass, -u "user:pass word": mask what follows the colon
_CURL_FLAG = r"(?<![A-Za-z0-9-])(?:-u[ \t]*|--user[ \t]+)"
_CURL_USER = re.compile(_CURL_FLAG + r"[^\s\"'\\:]*:(?P<bv>[^\s\"'\\]+)")
_CURL_USER_Q = re.compile(
    _CURL_FLAG + r"\\?(?P<q>[\"'])[^\"'\\\n:]*:(?P<qv>[^\"'\\\n]+)\\?(?P=q)")

# mysql / mariadb / mysqldump: -pVALUE (attached) is a password; "-p " prompts, so it is left alone.
# Only that token is masked, not the rest of the line.
_DB_CLIENT_LINE = re.compile(r"mysql|mariadb", re.IGNORECASE)
_DB_ATTACHED_P = re.compile(
    r"(?<![A-Za-z0-9-])-p(?:" + _QUOTED % "1," + r"|(?P<bv>[^\s\-]\S*))")

# <password>VALUE</password> and friends: mask the value, keep the tags
_XML_TAG = re.compile(
    r"<(?P<tag>password|passwd|secret|token|api[_-]?key|apikey|access[_-]?key|secret[_-]?key|"
    r"private[_-]?key|client[_-]?secret)>(?P<bv>[^<\r\n]+)</(?P=tag)>", re.IGNORECASE)

# sshpass -p VALUE (attached or after a space)
_SSHPASS_LINE = re.compile(r"sshpass", re.IGNORECASE)
_SSHPASS_P = re.compile(
    r"(?<![A-Za-z0-9-])-p[ \t]*(?:" + _QUOTED % "1," + r"|(?P<bv>\S+))")

# The only rest-of-line values that are NOT masked. Each must match the whole rest.
_CODE_EXEMPT = re.compile("|".join([
    r"(?:input|getpass|getpass\.getpass)\(\)",
    r"(?:os\.environ|environ|config|settings)\[[\"'][A-Z_][A-Z0-9_]*[\"']\]",
    r"(?:os\.getenv|getenv|os\.environ\.get|environ\.get|config\.get)\([\"'][A-Z_][A-Z0-9_]*[\"']\)",
    r"settings\.[A-Z_]+",
    r"self\.[a-z_]+",
    r"\"\"|''",
]))
_CODE_WORDS = {"true", "false", "none", "null", "str", "int", "bytes",
               "token", "secret", "password", "passwd", "pwd", "pass", "key", "api_key", "apikey"}
_OPENERS = ("(", "[", "{", '"""', "'''", "\\", "|", ">", "|-", ">-", "|+", ">+")
_NSIT_MARKERS = ("<!-- nsit:start -->", "<!-- nsit:end -->")
_ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\ufeff]")

_CANDIDATE = re.compile(r"[A-Za-z0-9+/=_\-]{32,}")


def _entropy(s):
    counts = {}
    for ch in s:
        counts[ch] = counts.get(ch, 0) + 1
    n = len(s)
    return -sum((c / n) * math.log2(c / n) for c in counts.values())


def _is_masked(value):
    return value.strip(" \t\"'\\") == MASK


def _rest_is_code(rest):
    """True only when the whole rest of the line is a known harmless form (see _CODE_EXEMPT)."""
    r = rest.strip()
    return (not r or r.lower() in _CODE_WORDS or _CODE_EXEMPT.fullmatch(r) is not None)


def _next_line_span(text, i):
    """Span of the content of the next non-empty line after position i (None if none)."""
    n = len(text)
    while i < n:
        while i < n and text[i] in "\r\n":
            i += 1
        end = i
        while end < n and text[end] not in "\r\n":
            end += 1
        line = text[i:end]
        if line.strip():
            return i + (len(line) - len(line.lstrip())), end
        i = end
    return None


def _mask_rest(pattern, text):
    """Mask everything after the keyword and separator to the end of the line.

    When nothing (or only an opening bracket or quote) follows, the next non-empty
    line is masked in full: the value is on the line below.
    """
    out, pos, count = [], 0, 0
    for m in pattern.finditer(text):
        if m.start() < pos:
            continue
        rest = m.group("rest")
        rs, re_ = m.span("rest")
        # an opener, a YAML block indicator or a comment: the value is on the next line
        opener = rest.strip() in _OPENERS or (rest.strip() == "#" or rest.strip().startswith("# "))
        if not opener and not _rest_is_code(rest) and not _is_masked(rest):
            out.append(text[pos:rs])
            out.append(MASK)
            pos = re_
            count += 1
        if not rest.strip() or opener:
            span = _next_line_span(text, re_)
            if span:
                ls, le = span
                line = text[ls:le]
                if not _is_masked(line) and line.strip() not in _NSIT_MARKERS:
                    out.append(text[pos:ls])
                    out.append(MASK)
                    pos = le
                    count += 1
    out.append(text[pos:])
    return "".join(out), count


def _mask_value(pattern, text):
    """Replace the value group (quoted or bare) of each match; return (text, count)."""
    found = [0]

    def repl(m):
        for g in ("qv", "bv"):
            if g in pattern.groupindex and m.group(g) is not None:
                break
        val = m.group(g)
        if not val or val.startswith("[secret"):
            return m.group(0)
        found[0] += 1
        s, e = m.span(g)
        base = m.start()
        whole = m.group(0)
        return whole[:s - base] + MASK + whole[e - base:]

    return pattern.sub(repl, text), found[0]


def _skip_candidate(s):
    """Long but readable names (kebab, snake, paths) are not secrets."""
    if not re.search(r"[-_/.]", s):
        return False
    return all(len(p) <= 24 and re.fullmatch(r"[a-z0-9]*", p) for p in re.split(r"[-_/.]", s))


def mask(text):
    """Return (masked_text, number_of_replacements)."""
    if not isinstance(text, str) or not text:
        return text, 0
    text = _ZERO_WIDTH.sub("", text)
    count = 0

    # 1. private key blocks (whole block if complete, else header to end of text)
    text, n = _PRIVATE_KEY.subn(MASK, text)
    count += n

    # 2. credentials inside URLs
    text, n = _URL_CREDS.subn(lambda m: m.group(1) + MASK + "@", text)
    count += n

    # 3. bearer tokens and Authorization headers
    text, n = _BEARER.subn("Bearer " + MASK, text)
    count += n
    text, n = _AUTH_HEADER.subn(lambda m: m.group(1) + MASK, text)
    count += n

    # 4. well-known token prefixes
    for pat in _TOKEN_PREFIXES:
        text, n = pat.subn(MASK, text)
        count += n

    # 5. key = value assignments, command-line flags, curl -u, phrase form
    for pat in (_ASSIGNMENT, _CLI_FLAG, _PHRASE):
        text, n = _mask_rest(pat, text)
        count += n
    for pat in (_CURL_USER_Q, _CURL_USER):
        text, n = _mask_value(pat, text)
        count += n

    # 6. mysql -pVALUE (the --password=VALUE form is covered by the flag rule above),
    #    sshpass -p VALUE, and XML tags
    for line_re, pat in ((_DB_CLIENT_LINE, _DB_ATTACHED_P), (_SSHPASS_LINE, _SSHPASS_P)):
        if line_re.search(text):
            out = []
            for line in text.split("\n"):
                if line_re.search(line):
                    line, n = _mask_value(pat, line)
                    count += n
                out.append(line)
            text = "\n".join(out)
    text, n = _mask_value(_XML_TAG, text)
    count += n

    # 7. long random-looking strings
    found = [0]

    def candidate(m):
        s = m.group(0)
        is_hash = len(s) in (40, 64) and re.fullmatch(r"[0-9a-fA-F]+", s) is not None
        if (any(c.isalpha() for c in s) and any(c.isdigit() for c in s)
                and s.count("/") <= 2 and (is_hash or _entropy(s) >= 3.5)
                and not _skip_candidate(s)):
            found[0] += 1
            return MASK
        return s

    text = _CANDIDATE.sub(candidate, text)
    count += found[0]
    return text, count


def contains_secret(text):
    return mask(text)[1] > 0


def mask_obj(obj):
    """Mask every string inside dicts and lists (keys are left as they are)."""
    if isinstance(obj, str):
        return mask(obj)
    if isinstance(obj, dict):
        out, total = {}, 0
        for k, v in obj.items():
            out[k], n = mask_obj(v)
            total += n
        return out, total
    if isinstance(obj, (list, tuple)):
        out, total = [], 0
        for v in obj:
            nv, n = mask_obj(v)
            out.append(nv)
            total += n
        return out, total
    return obj, 0


_SECRET_NAMES = [
    "*.pem", "*.key", "*.p12", "id_rsa*", "id_ed25519*", "id_ecdsa*", "id_dsa*",
    "credentials*", ".netrc", ".pypirc",
]
_SAFE_SUFFIXES = (".example", ".sample", ".template")


def is_secret_path(path):
    """True for files whose contents must never be read or quoted."""
    name = os.path.basename(str(path).replace("\\", "/"))
    if name == ".env" or name.startswith(".env."):
        return not name.endswith(_SAFE_SUFFIXES)
    return any(fnmatch.fnmatch(name, pat) for pat in _SECRET_NAMES)
