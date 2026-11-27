#!/usr/bin/env python3
"""Convert reliably identified formula images to MathJax across a Penkov static site.

Usage, from repository root (or any working directory):
  python3 convert_all_formula_images.py --root ~/Desktop/2penkov-website
  python3 convert_all_formula_images.py --root ~/Desktop/2penkov-website --apply

Default is audit/dry-run. --apply changes .php/.html/.htm pages, keeps a JSON report.
Conversions are based on explicit LaTeX alt/title annotations, never on a guess
from an image filename. Uncertain images are reported for manual interpretation.
"""
import argparse
import html
import json
import re
from collections import Counter
from pathlib import Path

IMG_RE = re.compile(r'<img\b(?:[^>"\']|"[^"]*"|\'[^\']*\')*>', re.IGNORECASE | re.DOTALL)
ATTR_RE = re.compile(r'([\w:-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s>]+))', re.IGNORECASE | re.DOTALL)
LATEX_DELIMS = (
    re.compile(r'^\s*\$\$(.*?)\$\$\s*$', re.DOTALL),
    re.compile(r'^\s*\$(.*?)\$\s*$', re.DOTALL),
    re.compile(r'^\s*\\\((.*?)\\\)\s*$', re.DOTALL),
    re.compile(r'^\s*\\\[(.*?)\\\]\s*$', re.DOTALL),
)
# Distinctively equation-like LaTeX commands. Do not treat plain prose as a formula.
FORMULA_COMMANDS = re.compile(r'\\(?:infty|frac|sqrt|mathfrak|mathbb|mathbf|mathcal|mathscr|mathrm|operatorname|alpha|beta|gamma|delta|epsilon|theta|lambda|mu|nu|pi|sigma|omega|sum|prod|int|partial|nabla|cdot|times|otimes|oplus|leq|geq|subset|supset|rightarrow|longrightarrow|lim|begin|end)\b')
OLD_MATHJAX = re.compile(r'https?://cdn\.mathjax\.org/mathjax/latest/MathJax\.js(?:\?[^"\'\s<>]*)?', re.I)
MATHJAX = 'https://cdn.jsdelivr.net/npm/mathjax@2.7.9/MathJax.js?config=TeX-AMS-MML_HTMLorMML'
SKIP_DIRS = {'.git', 'node_modules', 'vendor', 'MathJax-2.7-latest', '__pycache__'}


def decode(blob):
    try:
        return blob.decode('utf-8'), 'utf-8'
    except UnicodeDecodeError:
        return blob.decode('cp1252', errors='replace'), 'cp1252'


def attrs_of(tag):
    out = {}
    for key, a, b, c in ATTR_RE.findall(tag):
        out[key.lower()] = html.unescape(a or b or c)
    return out


def latex_from_image(tag):
    attrs = attrs_of(tag)
    src = attrs.get('src', '')
    alt = attrs.get('alt', '').strip()
    title = attrs.get('title', '').strip()
    for label in (alt, title):
        if not label:
            continue
        for regex in LATEX_DELIMS:
            match = regex.fullmatch(label)
            if match:
                expr = match.group(1).strip()
                if expr:
                    return normalize_formula(expr), src, 'delimited math alt/title'
        # Formula annotations sometimes omit $..$ entirely.
        if FORMULA_COMMANDS.search(label) and len(label) < 400 and not re.search(r'<[^>]+>', label):
            return normalize_formula(label), src, 'explicit LaTeX alt/title'
    return None, src, ''


def normalize_formula(expr):
    # Preserve the source's formula except for conventional Lie algebra typesetting.
    # Prevent converting a command (e.g. \\mathrm{gl}) by demanding an unescaped word.
    expr = re.sub(r'(?<![\\\w])(?P<name>gl|sl|so|sp)(?=\s*\()',
                  lambda m: '\\mathfrak{' + m.group('name') + '}', expr)
    return expr


def mathjax_available(s):
    return bool(re.search(r'MathJax(?:\.js|@)|tex-mml-chtml\.js|tex-chtml\.js', s, re.I))


def fix_one(path, root, apply):
    blob = path.read_bytes()
    source, original_encoding = decode(blob)
    occurrences, uncertain = [], []

    def replace(m):
        tag = m.group()
        formula, src, reason = latex_from_image(tag)
        location = source.count('\n', 0, m.start()) + 1
        rel = str(path.relative_to(root))
        if formula:
            occurrences.append({'file': rel, 'line': location, 'image': src, 'latex': formula, 'reason': reason})
            # MathJax 2 and 3 understand \\( ... \\) inline math.
            return r'\(' + formula + r'\)'
        attrs = attrs_of(tag)
        # Include every other image in audit, enabling a complete manual pass.
        uncertain.append({'file': rel, 'line': location, 'image': src,
                          'alt': attrs.get('alt', ''), 'title': attrs.get('title', '')})
        return tag

    changed = IMG_RE.sub(replace, source)
    if occurrences:
        changed = OLD_MATHJAX.sub(MATHJAX, changed)
        if not mathjax_available(changed):
            script = '<script defer src="' + MATHJAX.replace('&', '&amp;') + '"></script>'
            # If PHP page renders a shared header, inject script right after the first
            # opening PHP block; otherwise append to HTML header/body.
            if re.search(r'<head\b[^>]*>', changed, re.I):
                changed = re.sub(r'(<head\b[^>]*>)', lambda m: m.group(1) + '\n' + script, changed, count=1, flags=re.I)
            elif '<?php' in changed and '?>' in changed:
                # Place after first PHP block so includes render first and mathjax is loaded.
                changed = changed.replace('?>', '?>\n' + script, 1)
            else:
                changed = script + '\n' + changed
    if apply and changed != source:
        # Re-encode legacy bytes as UTF-8 only if they were already UTF-8;
        # for Windows-1252 keep encoding unless LaTeX introduced new Unicode.
        try:
            data = changed.encode(original_encoding)
        except UnicodeEncodeError:
            data = changed.encode('utf-8')
        path.write_bytes(data)
    return occurrences, uncertain, bool(changed != source)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.cwd(), help='Folder containing www/ and/or docs/')
    parser.add_argument('--apply', action='store_true', help='Actually modify pages (dry-run by default)')
    parser.add_argument('--report', default='formula_image_audit.json')
    args = parser.parse_args()
    root = args.root.expanduser().resolve()
    all_changes, all_images, files_changed = [], [], []
    targets = [p for p in (root / 'www', root / 'docs') if p.is_dir()]
    if not targets:
        parser.error('No www/ or docs/ directory in ' + str(root))
    pages = []
    for directory in targets:
        for p in directory.rglob('*'):
            if p.is_file() and p.suffix.lower() in {'.php', '.html', '.htm'} and not set(p.relative_to(directory).parts).intersection(SKIP_DIRS):
                pages.append(p)
    for p in pages:
        replacements, uncertain, changed = fix_one(p, root, args.apply)
        all_changes.extend(replacements)
        all_images.extend(uncertain)
        if changed:
            files_changed.append(str(p.relative_to(root)))

    report = {
        'mode': 'apply' if args.apply else 'dry-run', 'pages_scanned': len(pages),
        'images_converted': len(all_changes), 'files_changed': files_changed,
        'converted': all_changes, 'other_images_for_manual_review': all_images,
        'other_image_count': len(all_images),
        'by_source_file': dict(Counter(x['file'] for x in all_changes)),
        'note': ('All image tags without mathematical alt/title are only audited, not converted. '
                 'This cannot detect formulas whose meaning is stored only in their pixels.')
    }
    destination = root / args.report
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f"Scanned {len(pages)} pages. Convertible mathematical images: {len(all_changes)}.")
    print(f"Other images to review manually: {len(all_images)}. Files {'changed' if args.apply else 'that would change'}: {len(files_changed)}.")
    print('Report:', destination)
    for item in all_changes[:30]:
        print(f"  {item['file']}:{item['line']}  {item['image']}  ->  {item['latex']}")
    if not args.apply:
        print('DRY RUN — rerun with --apply to modify files.')

if __name__ == '__main__':
    main()
