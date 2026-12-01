from berlin_nights import content_filter
from berlin_nights.captions import build_caption, make_summary
from berlin_nights.textutil import clean_text, normalize_url, summarize


def test_normalize_url_strips_tracking_and_slash():
    a = normalize_url("https://Example.com/events/123/?utm_source=x&id=5#top")
    b = normalize_url("https://example.com/events/123?id=5&fbclid=abc")
    assert a == b == "https://example.com/events/123?id=5"


def test_clean_text_removes_links_and_hashtags():
    assert clean_text("Open air <b>Sunday</b> #techno #berlin https://x.y/z") == "Open air Sunday"


def test_summarize_keeps_whole_sentences():
    text = "First sentence here. " * 10 + "Last."
    out = summarize(text, 60)
    assert len(out) <= 60 and out.endswith(".")


def test_summarize_cuts_long_word_run():
    out = summarize("word " * 200, 50)
    assert out.endswith("…") and len(out) <= 51


def test_caption_escapes_html_and_links_source():
    cap = build_caption(title="A <b> & B", summary="Doors 23:00", source_name="Club",
                        source_url="https://club.example/e?a=1&b=2", signature="Berlin Nights")
    assert "<b>A &lt;b&gt; &amp; B</b>" in cap
    assert 'href="https://club.example/e?a=1&amp;b=2"' in cap
    assert cap.endswith("\nBerlin Nights")


def test_summary_drops_repeated_title():
    assert make_summary("Rave Friday\nDoors at 11.", title="Rave Friday", max_chars=200) == "Doors at 11."


def test_filter_clean_nightlife_text():
    assert content_filter.is_clean("New open air in Treptow this Saturday, line-up announced.")


def test_filter_flags_restricted_topics():
    reasons = content_filter.check("Vapes and vodka shots, only 10€, DM me")
    cats = {r.split(":")[0] for r in reasons}
    assert {"alcohol", "tobacco_vape", "sales"} <= cats


def test_filter_word_boundaries():
    # Biergarten / Rummelsburg / begin must not match bier / rum / gin
    assert content_filter.is_clean("Biergarten party in Rummelsburg will begin at noon")
