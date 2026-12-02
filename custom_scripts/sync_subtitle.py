#!/usr/bin/env python3
"""Medusa subtitle Extra Script: re-sync a freshly downloaded subtitle against its video using ffsubsync.

Uses the video's embedded subtitle stream as the sync reference when one exists
(more reliable than audio speech-detection), falling back to audio otherwise.
--split-penalty allows the offset to change across the timeline instead of one
fixed global offset, to handle inserted/removed scenes between the original
and the translation. --skip-sync-on-low-quality leaves the subtitle untouched
if the match still looks untrustworthy.
Also repairs cp1250-read-as-cp1252 mojibake for Czech/Slovak subtitles before syncing -
titulky.com occasionally hosts uploads saved with this encoding bug.
"""
import json
import subprocess
import sys

FFSUBSYNC = '/home/medusa/.local/bin/ffsubsync'
FFPROBE = '/usr/bin/ffprobe'

TEXT_SUBTITLE_CODECS = {'subrip', 'ass', 'ssa', 'mov_text', 'webvtt', 'text'}

MOJIBAKE_LANGUAGES = {'cze', 'slo'}
#: characters that only appear when cp1250 text gets saved after being misread as cp1252 -
#: legitimate Czech/Slovak text essentially never contains these
MOJIBAKE_TELLS = set('èïì¾åòøùÈÏÌ¼ÅÒØÙ')
#: safe control-char placeholder: round-trips unchanged through cp1252 -> cp1250, standing in
#: for 't'/'T' with caron, which cp1252 can't represent at all so it's always lost outright
#: (shown as U+FFFD) rather than merely corrupted into a different letter
MOJIBAKE_LOST_CHAR_PLACEHOLDER = '\x01'


def fix_mojibake_if_needed(subtitle_path, language):
    """Repair cp1250-read-as-cp1252 mojibake in-place if the subtitle looks affected."""
    if language not in MOJIBAKE_LANGUAGES:
        return
    try:
        with open(subtitle_path, encoding='utf-8') as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        return

    if sum(text.count(c) for c in MOJIBAKE_TELLS) < 3:
        return

    placeholder_text = text.replace('�', MOJIBAKE_LOST_CHAR_PLACEHOLDER)
    try:
        fixed = placeholder_text.encode('cp1252').decode('cp1250')
    except (UnicodeEncodeError, UnicodeDecodeError):
        return
    fixed = fixed.replace(MOJIBAKE_LOST_CHAR_PLACEHOLDER, 'ť')

    with open(subtitle_path, 'w', encoding='utf-8') as f:
        f.write(fixed)
    print('Repaired cp1250/cp1252 mojibake in {}'.format(subtitle_path))


def find_embedded_subtitle_index(video_path):
    """Return the ffmpeg subtitle-stream index (0:s:N) of the best text-based embedded subtitle, or None.

    Skips "forced" tracks: these only carry the handful of lines a release burns in for
    untranslated-on-screen dialogue (e.g. alien/fantasy languages), not the full dialogue, so
    using one as a sync reference means aligning a full-length subtitle against a sparse one -
    a near-guaranteed bad sync. A full track (regular or hearing-impaired) is what we want.
    """
    try:
        result = subprocess.run(
            [FFPROBE, '-v', 'error', '-select_streams', 's',
             '-show_entries', 'stream=codec_name:stream_disposition=forced',
             '-of', 'json', video_path],
            capture_output=True, text=True, timeout=30,
        )
        streams = json.loads(result.stdout)['streams']
    except Exception:
        return None

    candidates = [s for s in streams if s.get('codec_name') in TEXT_SUBTITLE_CODECS]
    full_tracks = [s for s in candidates if not s.get('disposition', {}).get('forced')]

    chosen = full_tracks[0] if full_tracks else (candidates[0] if candidates else None)
    if chosen is None:
        return None
    return streams.index(chosen)


def main():
    video_path, subtitle_path = sys.argv[1], sys.argv[2]
    language = sys.argv[3] if len(sys.argv) > 3 else None

    fix_mojibake_if_needed(subtitle_path, language)

    cmd = [FFSUBSYNC, video_path]
    stream_index = find_embedded_subtitle_index(video_path)
    if stream_index is not None:
        cmd += ['--reference-stream', '0:s:{}'.format(stream_index)]
    cmd += ['-i', subtitle_path, '-o', subtitle_path, '--split-penalty', '--skip-sync-on-low-quality']

    result = subprocess.run(cmd, capture_output=True, text=True)
    print(result.stdout)
    print(result.stderr, file=sys.stderr)  # ffsubsync logs its diagnostics here even on success
    sys.exit(0)  # never fail the subtitle download over a sync issue


if __name__ == '__main__':
    main()
