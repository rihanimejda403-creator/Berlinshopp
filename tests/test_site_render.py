from pathlib import Path

import pytest

from berlin_nights.site_render import (PLACEHOLDER, SiteError, main, parse_env, render,
                                       render_site, validate)

ROOT = Path(__file__).resolve().parent.parent
GOOD = """# comment
SITE_DOMAIN=www.BerlinDelivery.shop
SITE_NAME=Berlin Nights
CHANNEL_URL=https://t.me/bn_test
MEMBERS_URL=https://t.me/bn_gate_bot?start=site
LETSENCRYPT_EMAIL=ops@example.org
HOSTING_PROVIDER=Hostinger International Ltd.
IMPRESSUM_NAME="Ana <b>Muster</b> & Co"
IMPRESSUM_STREET=Weg 2
IMPRESSUM_CITY=10115 Berlin
CONTACT_EMAIL=hi@example.org
IMPRESSUM_VAT_LINE=Kleinunternehmer gemäß § 19 UStG
"""


def test_values_with_spaces_quotes_and_domain_normalised():
    v = validate(parse_env(GOOD))
    assert v["SITE_NAME"] == "Berlin Nights"
    assert v["SITE_DOMAIN"] == "berlindelivery.shop"
    assert v["IMPRESSUM_PHONE_LINE"] == ""


def test_example_values_and_bad_input_are_refused():
    example = (ROOT / "deploy/site.env.example").read_text()
    with pytest.raises(SiteError, match="example value"):
        validate(parse_env(example))
    bad = GOOD.replace("https://t.me/bn_test", "http://evil.example").replace("ops@example.org", "nope")
    with pytest.raises(SiteError) as e:
        validate(parse_env(bad))
    assert "CHANNEL_URL" in str(e.value) and "LETSENCRYPT_EMAIL" in str(e.value)
    with pytest.raises(SiteError, match="not a domain"):
        validate(parse_env(GOOD.replace("www.BerlinDelivery.shop", "bad domain;rm -rf")))


def test_html_is_escaped_and_unknown_placeholders_fail():
    v = validate(parse_env(GOOD))
    out = render("<p>${IMPRESSUM_NAME}</p>", v, escape=True)
    assert out == "<p>Ana &lt;b&gt;Muster&lt;/b&gt; &amp; Co</p>"
    with pytest.raises(SiteError):
        render("${NOPE}", v, escape=True)


def test_all_real_templates_render(tmp_path):
    v = validate(parse_env(GOOD))
    written = render_site(v, ROOT / "site", tmp_path)
    assert {"index.html", "impressum.html", "privacy.html", "style.css"} <= set(written)
    for name in ("index.html", "impressum.html", "privacy.html"):
        text = (tmp_path / name).read_text()
        # pages may contain JS template literals like ${accentColor}; only ${UPPER_CASE}
        # placeholders are ours, and render() already raises on any unknown one.
        assert not PLACEHOLDER.search(text), name
    assert "https://t.me/bn_test" in (tmp_path / "index.html").read_text()


def test_nginx_templates_keep_nginx_variables(tmp_path):
    env = tmp_path / "site.env"
    env.write_text(GOOD)
    for tpl in ("site-http.conf", "site-https.conf"):
        out = tmp_path / tpl
        assert main(["nginx", str(env), str(ROOT / "deploy/nginx" / tpl), str(out)]) == 0
        text = out.read_text()
        assert "server_name berlindelivery.shop www.berlindelivery.shop;" in text
        assert "$status" in text and "${" not in text
