from anime_skim_comic import subs

ASS = """[Script Info]
[V4+ Styles]
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,{\\i1}Hello, there{\\i0}\\Nfriend
Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,{\\i1}Hello, there{\\i0}\\Nfriend
Dialogue: 0,0:00:05.00,0:00:06.00,Default,,0,0,0,,Second line
Dialogue: 0,0:00:05.00,0:00:06.00,Whatever,,0,0,0,,{\\pos(10,20)}Shop Sign
Dialogue: 0,0:00:05.00,0:00:06.00,Whatever,,0,0,0,,{\\pos(10,20)}Shop
Dialogue: 0,0:00:07.00,0:00:08.00,Default,,0,0,0,,{\\pos(100,100)}Positioned dialogue
Dialogue: 0,0:00:10.00,0:00:11.00,OP Romaji,,0,0,0,,{\\k20}ka{\\k30}ra
Dialogue: 0,0:00:10.00,0:00:11.00,Anything,,0,0,0,,{\\k20}ka{\\k30}ra
Dialogue: 0,0:00:12.00,0:00:13.00,Signs,,0,0,0,,{\\p1}m 0 0 l 5 5{\\p0}
Dialogue: 0,0:00:14.00,0:00:15.00,Notes,,0,0,0,,Translator note
"""


def kinds():
    return [(e.text, e.kind) for e in subs.classify(subs.parse_ass(ASS))]


def test_strip_tags_and_dedupe():
    k = kinds()
    assert k.count(("Hello, there friend", "dialogue")) == 1


def test_dominant_style_positioned_stays_dialogue():
    assert ("Positioned dialogue", "dialogue") in kinds()


def test_signs_fragments_and_notes():
    k = kinds()
    assert ("Shop Sign", "sign") in k and ("Shop", "sign") not in k
    assert ("Translator note", "sign") in k


def test_song_by_style_and_karaoke_and_drawings_dropped():
    k = kinds()
    assert ("kara", "song") in [(t, kd) for t, kd in k]
    assert all("m 0 0" not in t for t, _ in k)


def test_srt():
    ev = subs.classify(
        subs.parse_srt(
            "1\n00:00:01,000 --> 00:00:02,500\n<i>Hi</i>\nthere\n\n2\n00:00:03,000 --> 00:00:04,000\nBye\n"
        )
    )
    assert [(e.text, e.start, e.end) for e in ev] == [
        ("Hi there", 1.0, 2.5),
        ("Bye", 3.0, 4.0),
    ]


def test_song_ranges_from_chapters_and_events():
    ch = [
        {"start_time": "0", "end_time": "10", "tags": {"title": "Prologue"}},
        {"start_time": "10", "end_time": "100", "tags": {"title": "OP"}},
    ]
    assert subs.song_ranges(ch, [])[0][:2] == (10.0, 100.0)
    evs = [subs.Event(t, t + 2, "x", "", "song") for t in range(0, 60, 3)]
    assert len(subs.song_ranges([], evs)) == 1
    assert subs.song_ranges([], []) == []


def test_pick_stream_rejects_image_only():
    import pytest

    streams = [
        {
            "index": 0,
            "codec_type": "subtitle",
            "codec_name": "hdmv_pgs_subtitle",
            "tags": {"language": "eng"},
        }
    ]
    with pytest.raises(subs.SubtitleError, match="image"):
        subs.english_text_streams(streams)
    streams.append(
        {
            "index": 1,
            "codec_type": "subtitle",
            "codec_name": "ass",
            "tags": {"language": "jpn"},
        }
    )
    with pytest.raises(subs.SubtitleError):
        subs.english_text_streams(streams)


def _sub(i, title, lang="eng", default=0, forced=0, codec="ass"):
    return {
        "index": i,
        "codec_type": "subtitle",
        "codec_name": codec,
        "tags": {"language": lang, "title": title},
        "disposition": {"default": default, "forced": forced},
    }


def test_pick_prefers_most_dialogue_not_first_or_default():
    streams = [_sub(3, "English_[NF]", default=1), _sub(4, "English_[NF]")]
    assert subs.pick_subtitle_stream(streams, {3: 9707, 4: 11972})["index"] == 4
    # without counts the default flag decides
    assert subs.pick_subtitle_stream(streams)["index"] == 3


def test_pick_skips_forced_and_signs_only_tracks():
    streams = [
        _sub(2, "English forced", forced=1),
        _sub(3, "English Signs & Songs"),
        _sub(4, "English"),
        _sub(5, "French", lang="fre"),
    ]
    # forced/signs tracks would win on raw counts here; they must not
    assert (
        subs.pick_subtitle_stream(streams, {2: 99999, 3: 99999, 4: 100})["index"] == 4
    )
    # a low-dialogue track in disguise (signs-only, untitled) loses to a full one
    streams = [_sub(1, ""), _sub(2, "")]
    assert subs.pick_subtitle_stream(streams, {1: 300, 2: 12000})["index"] == 2
    # nothing else left: flagged tracks are better than failing
    assert subs.pick_subtitle_stream([_sub(7, "signs")], {7: 10})["index"] == 7


def test_english_streams_excludes_other_languages():
    streams = [_sub(1, "French", lang="fre"), _sub(2, "English")]
    assert [s["index"] for s in subs.english_text_streams(streams)] == [2]
