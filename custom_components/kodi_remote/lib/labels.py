"""Readable text for streams and technical details (no Home Assistant).

The numbers in a track label are Kodi's stream index plus one, so two tracks never share a
label, and a label always names the track Kodi will switch to.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from .models import Stream

OFF: Final = "Off"
CODE_LENGTH: Final = 3

LANGUAGES: Final = {
    "ara": "Arabic",
    "chi": "Chinese",
    "zho": "Chinese",
    "cze": "Czech",
    "ces": "Czech",
    "dan": "Danish",
    "dut": "Dutch",
    "nld": "Dutch",
    "eng": "English",
    "fin": "Finnish",
    "fre": "French",
    "fra": "French",
    "ger": "German",
    "deu": "German",
    "gre": "Greek",
    "ell": "Greek",
    "heb": "Hebrew",
    "hin": "Hindi",
    "hun": "Hungarian",
    "ind": "Indonesian",
    "ita": "Italian",
    "jpn": "Japanese",
    "kor": "Korean",
    "nor": "Norwegian",
    "per": "Persian",
    "fas": "Persian",
    "pol": "Polish",
    "por": "Portuguese",
    "rum": "Romanian",
    "ron": "Romanian",
    "rus": "Russian",
    "spa": "Spanish",
    "swe": "Swedish",
    "tha": "Thai",
    "tur": "Turkish",
    "ukr": "Ukrainian",
    "urd": "Urdu",
    "vie": "Vietnamese",
    "und": "Unknown",
}
AUDIO_CODECS: Final = {
    "dtshd_ma": "DTS-HD MA",
    "dtshd_hra": "DTS-HD HRA",
    "dts": "DTS",
    "truehd": "TrueHD",
    "ac3": "AC3",
    "eac3": "E-AC3",
    "aac": "AAC",
    "flac": "FLAC",
    "mp3": "MP3",
    "opus": "Opus",
    "vorbis": "Vorbis",
    "pcm": "PCM",
}
VIDEO_CODECS: Final = {"hevc": "HEVC", "h264": "H.264", "avc": "H.264", "av1": "AV1"}
HDR: Final = {
    "hdr10": "HDR10",
    "hdr10plus": "HDR10+",
    "dolbyvision": "Dolby Vision",
    "hlg": "HLG",
}
LAYOUTS: Final = {1: "1.0", 2: "2.0", 3: "2.1", 4: "4.0", 5: "5.0", 6: "5.1", 7: "6.1", 8: "7.1"}


def language_name(code: str | None) -> str | None:
    """Return the English name of a three-letter language code; the code itself if unknown."""
    if not code:
        return None
    return LANGUAGES.get(code.casefold(), code.upper() if len(code) <= CODE_LENGTH else code)


def audio_codec_name(codec: str | None) -> str | None:
    """Return the name Kodi's skins show for an audio codec."""
    return AUDIO_CODECS.get(codec.casefold(), codec.upper()) if codec else None


def channel_layout(channels: int | None) -> str | None:
    """Return `5.1` for six channels, and so on; None when unknown."""
    if not isinstance(channels, int) or isinstance(channels, bool) or channels < 1:
        return None
    return LAYOUTS.get(channels, f"{channels}ch")


def audio_label(stream: Stream) -> str:
    """`2. Arabic DTS-HD MA 5.1` for the stream with index 1."""
    parts = [
        language_name(stream.language) or "Unknown",
        audio_codec_name(stream.codec),
        channel_layout(stream.channels),
    ]
    return f"{stream.index + 1}. " + " ".join(p for p in parts if p)


def subtitle_label(stream: Stream) -> str:
    """`3. Spanish (Latin American, SDH)` for the stream with index 2."""
    name = (stream.name or "").strip()
    language = language_name(stream.language)
    extras = [
        text
        for text, on in (
            (name, bool(name and language) and name.casefold() != (language or "").casefold()),
            ("Forced", stream.forced),
            ("SDH", stream.impaired and "sdh" not in name.casefold()),
        )
        if on
    ]
    base = language or name or "Unknown"
    suffix = f" ({', '.join(extras)})" if extras else ""
    return f"{stream.index + 1}. {base}{suffix}"


def video_summary(tech: dict[str, Any] | None) -> str | None:
    """`4K Dolby Vision HEVC 23.976`; None when nothing plays or the video is unknown."""
    if not tech or not (tech.get("resolution") or tech.get("video_codec")):
        return None
    resolution = str(tech.get("resolution") or "")
    if resolution.isdigit():
        resolution += "p"
    hdr = tech.get("hdr")
    codec = tech.get("video_codec")
    fps = tech.get("fps")
    parts = [
        resolution,
        HDR.get(str(hdr), str(hdr).upper()) if hdr else "",
        VIDEO_CODECS.get(str(codec).casefold(), str(codec).upper()) if codec else "",
        f"{fps:g}" if isinstance(fps, int | float) and not isinstance(fps, bool) and fps else "",
    ]
    return " ".join(p for p in parts if p) or None


def audio_summary(tech: dict[str, Any] | None) -> str | None:
    """`DTS-HD MA 5.1 passthrough`; None when nothing plays or the audio is unknown."""
    if not tech or not tech.get("audio_codec"):
        return None
    parts = [
        audio_codec_name(tech.get("audio_codec")),
        channel_layout(tech.get("channels")),
        "passthrough" if tech.get("passthrough") else None,
    ]
    return " ".join(p for p in parts if p)


def label_map(streams: list[Stream], labeler: Any) -> dict[str, int]:
    """Return label -> stream index in list order; a repeated label gets ` (2)`, ` (3)`, ..."""
    found: dict[str, int] = {}
    for stream in streams:
        label = base = labeler(stream)
        number = 1
        while label in found:
            number += 1
            label = f"{base} ({number})"
        found[label] = stream.index
    return found
