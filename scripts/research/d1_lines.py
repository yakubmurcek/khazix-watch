"""Patch-note line parser for the deep-dive round (d1_*): one riftpatchnotes line -> kind, % change, good/bad.

"Base damage increased to 80/140/200 from 70/110/150." -> {"cat": "damage", "pct": +0.29, "good": +1, "signed": +0.29}
The % change compares the mean of the listed values (mid rank / mid level). Lower-is-better stats (cooldown, cost,
cast time) flip the sign. "signed" = how much stronger the line makes the champion, in relative terms, capped at
+-100%. Lines without a "to X from Y" pair (bug fixes, new effects, removals) get pct None and count as qualitative.
"""
import re

PAIR = re.compile(r"^(?P<stat>.*?)\s+(?:(?:increased|reduced|decreased|lowered|raised|changed|adjusted|buffed|nerfed)\s+)?"
                  r"to\s+(?P<new>.*?)\s+from\s+(?P<old>.*?)\.?$", re.I)
VERB_PAIR = re.compile(r"^(?P<stat>.*?)\s+(?:increased|reduced|decreased|lowered|raised|changed|adjusted)\s+to\s+"
                       r"(?P<new>.*?)\s+from\s+(?P<old>.*?)\.?$", re.I)
LOWER_BETTER = re.compile(r"cooldown|recharge|\bcost\b|cast time|windup|wind-up|\bdelay\b|lockout|damage taken|"
                          r"time between|channel duration|arming time|static cooldown", re.I)
NOT_LOWER = re.compile(r"refund|reduction|reduced by|per hit|haste", re.I)
SIDE = re.compile(r"\bevolved\b|\bempowered\b|\benhanced\b|\bferocity\b|\bfury\b|\brage\b|\bmega\b|overheat|"
                  r"\btransform|\bform\b|\brecast\b|\bsecond cast\b|\bsubsequent\b|\bbonus (?:wall )?damage to\b|"
                  r"\bsweetspot|\bsweet spot\b|\bcritical\b|\bmaximum (?:bonus )?(?:damage|stacks)\b", re.I)
CATS = [
    ("pve", re.compile(r"monster|minion|\bjungle\b|\bcamps?\b|\bepic\b|structure|turret|tower|\bpets?\b|\bclones?\b|"
                       r"\bsoldiers?\b|\btibbers\b|\bdaisy\b", re.I)),
    ("cooldown", re.compile(r"cooldown|recharge|\bammo\b", re.I)),
    ("cost", re.compile(r"\bcost\b|\bmana\b|\benergy\b|\bfury\b|\bheat\b", re.I)),
    ("stats", None),  # set from the ability (GEN "Stats")
    ("ratio", re.compile(r"\bratio\b|\bscaling\b|% (?:bonus )?(?:AD|AP|armor|magic resist|health|mana)\b|"
                         r"per 100 (?:bonus )?(?:AD|AP)", re.I)),
    ("damage", re.compile(r"damage|attack speed|critical|\bon-hit\b|true damage|\bexecute\b|\bburn\b", re.I)),
    ("sustain", re.compile(r"\bheal|\bshield|life ?steal|omnivamp|grey health|regen|\barmor\b|magic resist|"
                           r"damage reduction|tenacity|\bhealth\b", re.I)),
    ("cc", re.compile(r"\bslow|\bstun|\broot|knock|silence|\bfear|charm|taunt|suppress|airborne|\bground|"
                      r"\bsleep|\bblind|\bduration\b", re.I)),
    ("mobility", re.compile(r"\brange\b|speed|radius|width|\bdash|distance|\bleap|\bsize\b|\barea\b", re.I)),
]
NUMS = re.compile(r"-?\d+(?:\.\d+)?")


def values(text):
    """Numbers of one side ("80/140/200", "22 to 141 (based on level)"), ignoring "per 100 AP" style divisors."""
    t = re.sub(r"\(based on [^)]*\)", "", text)
    t = re.sub(r"\bper\s+\d+(?:\.\d+)?%?\s*(?:bonus\s+)?\w+", "", t)
    t = re.sub(r"\(\s*\+[^)]*\)", "", t)  # "(+ 60% AP)" riders: the base part decides
    t = re.sub(r"\bat all ranks\b", "", t)
    t = re.sub(r"\blevels?\s+[\d/ ]+", "", t, flags=re.I)
    return [float(x) for x in NUMS.findall(t)]


def parse(line, ability="", ids=()):
    out = {"line": line, "pct": None, "cat": "qual", "good": 1, "side": False, "signed": None}
    if re.match(r"\s*(bug ?fix|new effect|removed|new:|updated|visual|tooltip)", line, re.I):
        out["cat"] = "bugfix" if re.match(r"\s*bug", line, re.I) else "qual"
        return out
    m = VERB_PAIR.match(line) or PAIR.match(line)
    if not m:
        return out
    stat, new, old = m.group("stat"), m.group("new"), m.group("old")
    a, b = values(new), values(old)
    if not a or not b:
        return out
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    if mb <= 0 or ma < 0:
        return out
    pct = ma / mb - 1
    ctx = f"{stat} {new}"
    lower = bool(LOWER_BETTER.search(stat)) and not NOT_LOWER.search(stat)
    out["good"] = -1 if lower else 1
    out["pct"] = pct
    out["signed"] = max(-1.0, min(1.0, out["good"] * pct))
    is_stats = "GEN" in ids and re.search(r"\bstats?\b", ability, re.I)
    for name, rx in CATS:
        if name == "stats":
            if is_stats and not re.search(r"\bcooldown\b", stat, re.I):
                out["cat"] = "stats"
                break
            continue
        if name == "ratio":
            if rx.search(stat) or re.search(r"%\s*(?:bonus\s+)?(?:AD|AP)\b", new):
                if not re.search(r"(?:target'?s?|maximum|max|missing|current) health", ctx, re.I):
                    out["cat"] = "ratio"
                    break
            continue
        if rx.search(stat):
            out["cat"] = name
            break
    else:
        out["cat"] = "other"
    out["side"] = bool(SIDE.search(ability) or SIDE.search(stat)) or out["cat"] == "pve"
    out["slot"] = (ids or ["?"])[0]
    return out
