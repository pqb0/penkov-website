#!/usr/bin/env python3
"""Fix inline and display LaTeX in generated static HTML (run after conversion)."""
import argparse
import re
from pathlib import Path

START = '<!-- PENKOV_MATHJAX_START -->'
END = '<!-- PENKOV_MATHJAX_END -->'
BLOCK = r'''<!-- PENKOV_MATHJAX_START -->
<script>
window.MathJax = {
  tex: {
    inlineMath: [['$', '$'], ['\\(', '\\)']],
    displayMath: [['$$', '$$'], ['\\[', '\\]']],
    processEscapes: true
  },
  options: {skipHtmlTags: ['script','noscript','style','textarea','pre','code']}
};
</script>
<script defer src="https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-chtml.js"></script>
<!-- PENKOV_MATHJAX_END -->'''

OLD = re.compile(r'<script\b(?=[^>]*\bsrc\s*=\s*["\'][^"\']*(?:MathJax\.js|mathjax@2|cdn\.mathjax\.org)[^"\']*["\'])[^>]*>\s*</script>', re.I | re.S)
MATH = re.compile(r'\$|\\\(|\\\[|\\begin\{')
BLOCK_RE = re.compile(re.escape(START) + r'.*?' + re.escape(END), re.S)


def fix(html):
    if START in html and END in html and not OLD.search(html):
        return html
    orig = html
    html = BLOCK_RE.sub('', html)
    found_old = bool(OLD.search(html))
    html = OLD.sub('', html)
    if not (found_old or MATH.search(html)):
        return orig
    body = re.search(r'</body\s*>', html, re.I)
    pos = body.start() if body else len(html)
    return html[:pos] + '\n' + BLOCK + '\n' + html[pos:]


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--docs', default='docs', type=Path)
    p.add_argument('--dry-run', action='store_true')
    a = p.parse_args()
    files = sorted(a.docs.rglob('*.html'))
    if not files:
        p.error(f'No HTML files found in {a.docs}')
    n = 0
    for path in files:
        data = path.read_bytes()
        try: old = data.decode('utf-8')
        except UnicodeDecodeError: old = data.decode('cp1252')
        new = fix(old)
        if new != old:
            n += 1
            print(('Would fix ' if a.dry_run else 'Fixed ') + str(path))
            if not a.dry_run:
                path.write_text(new, encoding='utf-8')
    print(f'{n} changed / {len(files)} HTML files scanned')

if __name__ == '__main__':
    main()
