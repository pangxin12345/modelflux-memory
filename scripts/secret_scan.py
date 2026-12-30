#!/usr/bin/env python3
"""
secret_scan.py — modelflux-memory 写入前密钥/凭据扫描（第 2 层防线）。

用法：
  python3 secret_scan.py "要写入的 episode_body 文本"
  echo "$body" | python3 secret_scan.py
  python3 secret_scan.py --file /path/to/body.txt

退出码：
  0 = 干净，可安全 add_memory
  1 = 命中敏感模式，需脱敏改写后再写
"""
import argparse
import json
import re
import sys

PATTERNS = [
    ("api_key", re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}")),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{16,}")),
    ("authorization_header", re.compile(r"(?i)^\s*authorization\s*:\s*\S+")),
    ("password_kv", re.compile(r"(?i)(password|passwd|pwd|密码)\s*[:=]\s*\S+")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,}")),
    ("cookie_header", re.compile(r"(?i)\bcookie\s*[:=]\s*\S+")),
    ("basic_auth", re.compile(r"(?i)\bbasic\s+[A-Za-z0-9+/=]{16,}")),
    ("ssh_public_private", re.compile(r"\bssh-(rsa|ed25519|dss)\s+[A-Za-z0-9+/=]{32,}")),
    ("aws_key", re.compile(r"\b(AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}")),
    ("postgres_dsn", re.compile(r"(?i)\bpostgres(ql)?://[^\s:]+:[^\s@]+@")),
    ("mysql_dsn", re.compile(r"(?i)\bmysql://[^\s:]+:[^\s@]+@")),
    ("redis_dsn", re.compile(r"(?i)\brediss?://[^\s:]*:[^\s@]+@")),
]

# 白名单：明显是脱敏描述/示例而非真密钥时跳过（前后带 … 或 ** 的短前缀）
REDACTED_HINT = re.compile(r"(?i)(脱敏|masked|redacted|\.\.\.|…|\*\*\*)")


def scan(text: str):
    findings = []
    for name, pat in PATTERNS:
        for m in pat.finditer(text):
            hit = m.group(0)
            ctx = text[max(0, m.start() - 40):m.end() + 40].replace("\n", " ")
            if REDACTED_HINT.search(ctx):
                continue  # 上下文已声明是脱敏/示例
            findings.append({"type": name, "match": hit[:60], "context": ctx})
    return findings


def main():
    ap = argparse.ArgumentParser(description="modelflux-memory 写入前密钥扫描")
    ap.add_argument("body", nargs="?", help="episode_body 文本")
    ap.add_argument("--file", help="从文件读取 episode_body")
    args = ap.parse_args()

    if args.file:
        with open(args.file, encoding="utf-8") as f:
            text = f.read()
    elif args.body:
        text = args.body
    else:
        text = sys.stdin.read()

    findings = scan(text)
    if not findings:
        print(json.dumps({"clean": True}, ensure_ascii=False))
        sys.exit(0)

    print(json.dumps({
        "clean": False,
        "findings": findings,
        "hint": "命中敏感模式：脱敏改写 episode_body 后再 add_memory；已声明脱敏的上下文会自动跳过。",
    }, ensure_ascii=False, indent=2))
    sys.exit(1)


if __name__ == "__main__":
    main()