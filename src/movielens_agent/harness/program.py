"""A tiny, non-eval interpreter for the permitted TypeScript tool program.

Only string array literals, for-of, await evaluate, summary projection, push
and return are supported. Parse the whole body before the first side effect.
"""
import json
import re
from dataclasses import dataclass


_IDENTIFIER = r'[A-Za-z_][A-Za-z_0-9]*'
_BODY = re.compile(rf'''
    \s*const\s+(?P<items>{_IDENTIFIER})\s*(?::\s*string\s*\[\s*\])?\s*=\s*
    (?P<genres>\[[^\[\]]+\])\s*;?\s*
    const\s+(?P<out>{_IDENTIFIER})\s*(?::\s*Summary\s*\[\s*\])?\s*=\s*\[\s*\]\s*;?\s*
    for\s*\(\s*const\s+(?P<item>{_IDENTIFIER})\s+of\s+(?P=items)\s*\)\s*\{{\s*
    const\s+(?P<report>{_IDENTIFIER})\s*=\s*await\s+evaluate\s*\(\s*(?P=item)\s*\)\s*;?\s*
    (?P=out)\s*\.\s*push\s*\(\s*(?P=report)\s*\.\s*summary\s*\)\s*;?\s*
    \}}\s*;?\s*return\s+(?P=out)\s*;?\s*
''', re.VERBOSE)


@dataclass(frozen=True)
class Program:
    genres: tuple[str, ...]

    @classmethod
    def parse(cls, source, allowed):
        if not isinstance(source, str) or len(source) > 2500:
            raise ValueError('Expected a short TypeScript function body')
        match = _BODY.fullmatch(source)
        if not match:
            raise ValueError('Unsupported TypeScript; follow the tool signature exactly')
        names = {match[n] for n in ('items', 'out', 'item', 'report')}
        if len(names) != 4 or names & {'evaluate', 'return', 'await', 'const', 'for', 'let', 'var'}:
            raise ValueError('Invalid or shadowed variable')
        genres = json.loads(match['genres'])
        if genres != list(allowed):
            raise ValueError('The loop must use exactly the requested genres in order')
        return cls(tuple(genres))

    def run(self, evaluate):
        rows = []
        for genre in self.genres:
            report = evaluate(genre)
            rows.append(report['summary'])
        return rows
