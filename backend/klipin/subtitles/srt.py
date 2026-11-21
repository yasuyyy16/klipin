"""Generator file SubRip (.srt) dari baris subtitle Klip (FR-018, ADR-005)."""

from collections.abc import Sequence

from klipin.subtitles.build import SubtitleLine


def format_timestamp(ms: int) -> str:
    """Format milidetik menjadi stempel waktu SRT `HH:MM:SS,mmm`."""
    clamped = max(0, int(ms))
    total_s, millis = divmod(clamped, 1000)
    total_m, sec = divmod(total_s, 60)
    hour, minute = divmod(total_m, 60)
    return f"{hour:02d}:{minute:02d}:{sec:02d},{millis:03d}"


def to_srt(lines: Sequence[SubtitleLine], clip_start_ms: int = 0) -> str:
    """Konversi baris subtitle Klip ke teks SRT dengan waktu relatif terhadap awal Klip."""
    if not lines:
        return ""
    blocks: list[str] = []
    for idx, line in enumerate(lines, start=1):
        start_rel = max(0, int(line.start_ms) - int(clip_start_ms))
        end_rel = max(start_rel + 1, int(line.end_ms) - int(clip_start_ms))
        blocks.append(f"{idx}\n{format_timestamp(start_rel)} --> {format_timestamp(end_rel)}\n{line.text}")
    return "\n\n".join(blocks) + "\n"
