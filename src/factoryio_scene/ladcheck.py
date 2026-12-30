"""Structural validation of SimaticML LAD (``FlgNet``) block exports.

Catches the mistakes that make ``ImportPlcBlock`` fail *after* it has already
touched the target block -- the worst kind, because the block is left
inconsistent.  Verified against a real failure:

    The connection named 'out' at the part with UId '43' is used multiple
    times at the cables.

which happens when one network's series output is wired into two timers.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

_NETWORK_RE = re.compile(r"<SW\.Blocks\.CompileUnit\b.*?</SW\.Blocks\.CompileUnit>", re.S)
_PART_RE = re.compile(r'<Part Name="([^"]+)" UId="(\d+)"', re.S)
_ACCESS_RE = re.compile(r'<Access [^>]*UId="(\d+)"', re.S)
_WIRE_RE = re.compile(r"<Wire UId=\"(\d+)\">(.*?)</Wire>", re.S)
_NAME_CON_RE = re.compile(r'<NameCon UId="(\d+)" Name="([^"]+)"')
_IDENT_CON_RE = re.compile(r'<IdentCon UId="(\d+)"')
_OPEN_CON_RE = re.compile(r"<OpenCon")
_POWERRAIL_RE = re.compile(r"<Powerrail")


def _networks(xml: str) -> List[str]:
    return _NETWORK_RE.findall(xml)


def validate_lad(xml: str, known_symbols: Optional[List[str]] = None) -> dict:
    """Return ``{"ok": bool, "issues": [...], "network_count": int}``."""
    issues: List[dict] = []
    nets = _networks(xml)
    if not nets:
        return {"ok": False, "network_count": 0, "issue_count": 1, "error_count": 1,
                "issues": [{"code": "NO_NETWORKS", "level": "error",
                            "message": "没有找到 <SW.Blocks.CompileUnit> 段（不是 LAD 块？）"}]}

    known = set(known_symbols or [])
    for idx, net in enumerate(nets, 1):
        title = ""
        m = re.search(r'CompositionName="Title".*?<Text>([^<]*)</Text>', net, re.S)
        if m:
            title = m.group(1).strip()

        # 1) exactly one power rail
        rails = len(_POWERRAIL_RE.findall(net))
        if rails == 0:
            issues.append({"code": "NO_POWERRAIL", "level": "error",
                           "network": idx, "title": title,
                           "message": "网络 %d 没有 Powerrail" % idx})
        elif rails > 1:
            issues.append({"code": "MULTIPLE_POWERRAIL", "level": "error",
                           "network": idx, "title": title,
                           "message": "网络 %d 有 %d 个 Powerrail（只允许 1 个）" % (idx, rails)})

        # 2) every part's "out" may appear in at most one wire
        out_uses: Dict[str, int] = {}
        for wm in _WIRE_RE.finditer(net):
            body = wm.group(2)
            for nm in _NAME_CON_RE.finditer(body):
                if nm.group(2) == "out":
                    out_uses[nm.group(1)] = out_uses.get(nm.group(1), 0) + 1
        for uid, n in out_uses.items():
            if n > 1:
                issues.append({
                    "code": "OUT_USED_MULTIPLE_TIMES", "level": "error",
                    "network": idx, "title": title, "uid": uid,
                    "message": ("网络 %d 的 UId %s 的 out 被 %d 条 Wire 使用"
                                "（一个 out 只能出现在一条 Wire 里；"
                                "多输出要 fan-out 到同一条线）" % (idx, uid, n)),
                    "suggestion": "把多个输出合并到同一条 Wire，或拆成多个网络",
                })

        # 3) TON parts must have their Q wired to a coil
        for pm in _PART_RE.finditer(net):
            if pm.group(1) != "TON":
                continue
            ton_uid = pm.group(2)
            has_q = re.search(r'<NameCon UId="%s" Name="Q"' % ton_uid, net)
            if not has_q:
                issues.append({"code": "TON_Q_NOT_WIRED", "level": "error",
                               "network": idx, "title": title, "uid": ton_uid,
                               "message": "网络 %d 的 TON(UId %s) 的 Q 没有接线" % (idx, ton_uid)})

        # 4) symbols referenced must exist in the tag table (when supplied)
        if known:
            for am in re.finditer(r'<Access Scope="GlobalVariable"[^>]*>\s*<Symbol>\s*'
                                  r'<Component Name="([^"]+)"', net, re.S):
                sym = am.group(1)
                if sym not in known:
                    issues.append({"code": "UNKNOWN_SYMBOL", "level": "warn",
                                   "network": idx, "title": title, "symbol": sym,
                                   "message": "网络 %d 引用了标签表里没有的符号 %s" % (idx, sym)})

    errors = [i for i in issues if i["level"] == "error"]
    return {
        "ok": not errors,
        "network_count": len(nets),
        "issue_count": len(issues),
        "error_count": len(errors),
        "issues": issues,
    }
