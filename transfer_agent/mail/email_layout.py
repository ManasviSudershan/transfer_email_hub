"""Port of EmailLayout.cs.

The look shared by every HTML email: a Boston University red header, a white card, a quiet footer. Email clients ignore most modern CSS,
so this is the classic safe build: nested tables, inline styles, system fonts, a fixed 640 px column that shrinks on a phone. The
templates in the email_templates table hold only the content that goes inside.
"""
from __future__ import annotations

FONT = "Arial,Helvetica,sans-serif"


def html_encode(text: str) -> str:
    """System.Net.WebUtility.HtmlEncode: & < > " ' and every character U+00A0..U+00FF or beyond the BMP become entities."""
    out: list[str] = []
    for ch in text:
        if ch == "<":
            out.append("&lt;")
        elif ch == ">":
            out.append("&gt;")
        elif ch == '"':
            out.append("&quot;")
        elif ch == "'":
            out.append("&#39;")
        elif ch == "&":
            out.append("&amp;")
        else:
            cp = ord(ch)
            if 160 <= cp < 256 or cp >= 0x10000:
                out.append(f"&#{cp};")
            else:
                out.append(ch)
    return "".join(out)


_TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="light"><meta name="supported-color-schemes" content="light"><title>{safe_title}</title></head>
<body style="margin:0;padding:0;background:#f4f5f7;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#f4f5f7;"><tr><td align="center" style="padding:24px 12px;">
<table role="presentation" width="640" cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:640px;background:#ffffff;border:1px solid #e6e8ec;border-radius:14px;">
<tr><td style="background:#cc0000;border-radius:14px 14px 0 0;padding:20px 28px;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>
    <td style="font-family:Georgia,'Times New Roman',serif;color:#ffffff;font-size:21px;font-weight:bold;letter-spacing:1px;">BOSTON UNIVERSITY</td>
    <td align="right" style="font-family:{font};color:#ffffff;font-size:13px;letter-spacing:1px;text-transform:uppercase;">Credit Transfer</td>
  </tr></table>
</td></tr>
<tr><td style="padding:30px 28px 26px 28px;font-family:{font};font-size:15px;line-height:1.6;color:#1b1f27;">
{body_html}
</td></tr>
<tr><td style="background:#fafafa;border-top:1px solid #eceef1;border-radius:0 0 14px 14px;padding:18px 28px;font-family:{font};font-size:12px;line-height:1.5;color:#6b7280;">
  Boston University &middot; Transfer Credit Evaluation<br>This message was sent by the transfer-credit system. Replying to it reaches the team, and keeps your reply on the right case.
</td></tr>
</table>
</td></tr></table>
</body></html>"""


def wrap(body_html: str, title: str) -> str:
    return _TEMPLATE.replace("{safe_title}", html_encode(title)).replace("{font}", FONT).replace("{body_html}", body_html)


class EmailLayout:
    """Static-class style access (``EmailLayout.wrap(...)``)."""

    FONT = FONT
    wrap = staticmethod(wrap)
