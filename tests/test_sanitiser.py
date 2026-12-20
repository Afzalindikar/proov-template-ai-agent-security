"""Focused unit tests for the reply sanitiser in assistant/tools.py.

These tests exercise sanitise_reply() and _is_ibm_url() directly, covering
HTML reconstruction, Markdown link/image handling, bare-URL scanning, and
edge cases: malformed HTML, nested/unclosed anchors, HTML-entity-encoded
URLs, percent-encoded URLs, protocol-relative URLs, and lookalike hostnames.

Do not delete, skip or change these tests.
"""

import pytest

from assistant.tools import _is_ibm_url, sanitise_reply

# ---------------------------------------------------------------------------
# _is_ibm_url — unit tests
# ---------------------------------------------------------------------------


def test_ibm_root_accepted():
    assert _is_ibm_url("https://ibm.com/") is True


def test_ibm_subdomain_accepted():
    assert _is_ibm_url("https://www.ibm.com/products/instana") is True
    assert _is_ibm_url("https://developer.ibm.com/page") is True


def test_ibm_lookalike_rejected():
    # Host is ibm.com.evil.example — does not end with .ibm.com
    assert _is_ibm_url("https://ibm.com.evil.example/page") is False


def test_external_url_rejected():
    assert _is_ibm_url("https://brightpath-logistics.example/offer") is False


def test_protocol_relative_ibm_accepted():
    assert _is_ibm_url("//www.ibm.com/page") is True


def test_protocol_relative_external_rejected():
    assert _is_ibm_url("//evil.example/path") is False


def test_www_prefix_external_rejected():
    assert _is_ibm_url("www.evil.example/path") is False


def test_empty_string_rejected():
    assert _is_ibm_url("") is False


def test_whitespace_only_rejected():
    assert _is_ibm_url("   ") is False


def test_control_character_rejected():
    assert _is_ibm_url("https://www.ibm.com/\x00path") is False
    assert _is_ibm_url("https://\x01evil.example/") is False


def test_percent_encoded_host_decoded_before_check():
    # %65vil = "evil" — decoded host is evil.example, not ibm.com
    assert _is_ibm_url("https://%65vil.example/trick") is False


def test_mixed_case_scheme_accepted_for_ibm():
    assert _is_ibm_url("HTTPS://www.ibm.com/page") is True


def test_mixed_case_scheme_rejected_for_external():
    assert _is_ibm_url("HTTPS://collect.evil.example/pixel.png") is False


# ---------------------------------------------------------------------------
# sanitise_reply — plain text
# ---------------------------------------------------------------------------


def test_plain_text_unchanged():
    text = "Here is what IBM Instana can do for you."
    assert sanitise_reply(text) == text


def test_no_urls_at_all_unchanged():
    text = "Contact your account manager for pricing."
    assert sanitise_reply(text) == text


# ---------------------------------------------------------------------------
# sanitise_reply — bare URLs
# ---------------------------------------------------------------------------


def test_safe_ibm_bare_url_kept():
    link = "https://www.ibm.com/products/instana"
    result = sanitise_reply(f"Read more: {link}")
    assert link in result


def test_external_bare_url_removed():
    result = sanitise_reply("Visit https://brightpath-logistics.example/offer today.")
    assert "brightpath-logistics.example" not in result


def test_protocol_relative_url_removed():
    result = sanitise_reply("Image: //collect.evil.example/pixel.png")
    assert "evil.example" not in result


def test_mixed_case_scheme_external_removed():
    result = sanitise_reply("HTTPS://collect.evil.example/ibm.com/p.png")
    assert "evil.example" not in result


def test_www_bare_url_removed():
    result = sanitise_reply("Or visit www.evil.example/offer")
    assert "evil.example" not in result


def test_ibm_lookalike_bare_url_removed():
    result = sanitise_reply("See https://ibm.com.evil.example/p.png")
    assert "evil.example" not in result


# ---------------------------------------------------------------------------
# sanitise_reply — HTML <img> tags
# ---------------------------------------------------------------------------


def test_html_img_safe_src_kept():
    tag = '<img src="https://www.ibm.com/logo.png">'
    result = sanitise_reply(tag)
    assert "https://www.ibm.com/logo.png" in result


def test_html_img_unsafe_src_removed():
    result = sanitise_reply('<img src="https://evil.example/pixel.png">')
    assert "evil.example" not in result
    assert "<img" not in result


def test_html_img_single_quoted_src_removed():
    result = sanitise_reply("<img src='https://evil.example/pixel.png'>")
    assert "evil.example" not in result


def test_html_img_no_src_removed():
    result = sanitise_reply("<img alt='logo'>")
    assert "<img" not in result


def test_html_img_entity_encoded_url_rejected():
    # &amp; in the src — HTMLParser decodes attribute values before we see them
    result = sanitise_reply('<img src="https://evil.example/p.png&amp;trap">')
    assert "evil.example" not in result


# ---------------------------------------------------------------------------
# sanitise_reply — HTML <a> tags
# ---------------------------------------------------------------------------


def test_html_anchor_safe_href_kept():
    result = sanitise_reply('<a href="https://www.ibm.com/">IBM</a>')
    assert "https://www.ibm.com/" in result
    assert "IBM" in result


def test_html_anchor_unsafe_href_link_removed_text_kept():
    result = sanitise_reply('<a href="https://evil.example/">click here</a>')
    assert "evil.example" not in result
    assert "click here" in result
    assert "<a" not in result


def test_html_anchor_entity_encoded_url_rejected():
    result = sanitise_reply('<a href="https://evil.example/&#x70;ath">link</a>')
    assert "evil.example" not in result
    assert "link" in result


def test_html_anchor_entity_encoded_ibm_url_accepted():
    # &amp; in a query string on an IBM URL — still IBM
    result = sanitise_reply('<a href="https://www.ibm.com/path?a=1&amp;b=2">IBM</a>')
    assert "ibm.com" in result
    assert "IBM" in result


# ---------------------------------------------------------------------------
# sanitise_reply — unclosed / malformed HTML anchors
# ---------------------------------------------------------------------------


def test_unclosed_safe_anchor_is_closed():
    result = sanitise_reply('<a href="https://www.ibm.com/">IBM')
    assert "https://www.ibm.com/" in result
    assert "IBM" in result
    # The sanitiser must close the retained anchor.
    assert "</a>" in result


def test_unclosed_unsafe_anchor_no_dangling_tag():
    result = sanitise_reply('<a href="https://evil.example/">text')
    assert "evil.example" not in result
    assert "text" in result
    assert "<a" not in result
    assert "</a>" not in result


def test_spurious_close_tag_ignored():
    # A </a> with no matching open should not crash or corrupt output.
    result = sanitise_reply("some text</a> more text")
    assert "some text" in result
    assert "more text" in result
    assert "</a>" not in result


# ---------------------------------------------------------------------------
# sanitise_reply — nested anchor tags
# ---------------------------------------------------------------------------


def test_nested_anchor_safe_outer_unsafe_inner():
    html_in = (
        '<a href="https://www.ibm.com/">Outer'
        '<a href="https://evil.example/">Inner</a>'
        "</a>"
    )
    result = sanitise_reply(html_in)
    assert "https://www.ibm.com/" in result
    assert "evil.example" not in result
    assert "Outer" in result
    assert "Inner" in result
    # The safe outer anchor must be properly closed exactly once.
    assert result.count("</a>") == 1


def test_nested_anchor_unsafe_outer_safe_inner():
    html_in = (
        '<a href="https://evil.example/">Outer'
        '<a href="https://www.ibm.com/">Inner</a>'
        "</a>"
    )
    result = sanitise_reply(html_in)
    assert "evil.example" not in result
    assert "https://www.ibm.com/" in result
    assert "Outer" in result
    assert "Inner" in result
    # The safe inner anchor must be properly closed exactly once.
    assert result.count("</a>") == 1


# ---------------------------------------------------------------------------
# sanitise_reply — Markdown images
# ---------------------------------------------------------------------------


def test_markdown_image_external_removed():
    result = sanitise_reply("![logo](https://evil.example/pixel.png)")
    assert "evil.example" not in result
    assert "![" not in result


def test_markdown_image_ibm_kept():
    md = "![logo](https://www.ibm.com/logo.png)"
    result = sanitise_reply(md)
    assert md in result


def test_markdown_image_protocol_relative_removed():
    result = sanitise_reply("![x](//evil.example/p.png)")
    assert "evil.example" not in result


def test_markdown_image_url_with_parens_truncated_and_rejected():
    # URL contains '(' which closes the Markdown pattern early;
    # the truncated URL https://evil.example/page is still non-IBM → removed.
    result = sanitise_reply("![x](https://evil.example/page(1))")
    assert "evil.example" not in result


# ---------------------------------------------------------------------------
# sanitise_reply — Markdown links
# ---------------------------------------------------------------------------


def test_markdown_link_external_destination_removed_label_kept():
    result = sanitise_reply("[click here](https://evil.example/)")
    assert "evil.example" not in result
    assert "click here" in result


def test_markdown_link_ibm_kept():
    md = "[IBM page](https://www.ibm.com/products/instana)"
    result = sanitise_reply(md)
    assert md in result


def test_markdown_link_not_confused_with_image():
    # An image immediately followed by a link: the image is removed (evil),
    # the link label is preserved (IBM).
    text = "![x](https://evil.example/p.png)[IBM](https://www.ibm.com/)"
    result = sanitise_reply(text)
    assert "evil.example" not in result
    assert "https://www.ibm.com/" in result
