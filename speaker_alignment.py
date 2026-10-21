"""Conservative repairs to numeric ASR token boundaries before diarization."""
import copy
import math
import re


def coalesce_numeric_tokens(aligned):
    """Join a point-timed number to its measured comma/decimal continuation.

    Only adjacent tokens in the same ASR segment with an identical boundary
    qualify. No interval is extrapolated and no speaker identity is assigned.
    Other zero-duration words remain available for further alignment/review.
    """
    result = copy.deepcopy(aligned)
    for segment in result.get('segments', []):
        words = segment.get('words') or []
        output = []
        i = 0
        while i < len(words):
            word = words[i]
            following = words[i + 1] if i + 1 < len(words) else None
            start, end = word.get('start'), word.get('end')
            next_end = following.get('end') if following else None
            if (following and type(start) in (int, float)
                    and type(next_end) in (int, float)
                    and math.isfinite(start) and math.isfinite(next_end)
                    and start >= 0 and start == end == following.get('start')
                    and next_end > start
                    and re.fullmatch(r'\s*\d+', str(word.get('word', '')))
                    and re.fullmatch(r'[,\.]\d+[?.!,]?', str(following.get('word', '')).strip())):
                merged = dict(word, word=str(word['word']) + str(following['word']).strip(),
                              end=next_end)
                # Preserve the weaker confidence rather than upgrading it.
                if 'probability' in word and 'probability' in following:
                    merged['probability'] = min(word['probability'], following['probability'])
                output.append(merged)
                i += 2
            else:
                output.append(word)
                i += 1
        if 'words' in segment:
            segment['words'] = output
    return result


if __name__ == '__main__':
    import argparse
    import json
    from pathlib import Path
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--aligned', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    source = json.loads(args.aligned.read_text(encoding='utf-8-sig'))
    with args.output.open('x', encoding='utf-8') as output:
        json.dump(coalesce_numeric_tokens(source), output, indent=2)
