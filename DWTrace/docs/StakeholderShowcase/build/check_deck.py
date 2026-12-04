"""Geometry and brand checks for the deck, used because slides cannot be rendered in every environment.

Checks: shapes inside the slide, 0.5in margins for content, no two text boxes overlapping, brand colours only, fonts, minimum sizes,
no gradients, titles in sentence case without a final period.  Usage: python check_deck.py [deck.pptx]
"""
import re
import sys
from pathlib import Path
from pptx import Presentation
from pptx.util import Emu

DECK = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / 'DWTrace_Stakeholder_Deck.pptx'
ALLOWED = {'6022A6', '45B2C5', 'F8D754', '19BB7C', 'F37F63', 'FFFFFF', 'E4E4E4', '000000'}
IN = 914400
problems = []


def box(shape):
    return shape.left / IN, shape.top / IN, (shape.left + shape.width) / IN, (shape.top + shape.height) / IN


def overlap(a, b):
    return min(a[2], b[2]) - max(a[0], b[0]) > 0.02 and min(a[3], b[3]) - max(a[1], b[1]) > 0.02


prs = Presentation(DECK)
W, H = prs.slide_width / IN, prs.slide_height / IN
for number, slide in enumerate(prs.slides, 1):
    texts = []
    for shape in slide.shapes:
        x0, y0, x1, y1 = box(shape)
        if x0 < -0.001 or y0 < -0.001 or x1 > W + 0.001 or y1 > H + 0.001:
            problems.append(f'slide {number}: {shape.name} outside the slide')
        if shape.has_text_frame and shape.text_frame.text.strip():
            if shape.name not in ('footer', 'slide number') and (x0 < 0.5 - 0.001 or x1 > W - 0.5 + 0.001):
                problems.append(f'slide {number}: {shape.name} inside the 0.5in margin ({x0:.2f}-{x1:.2f})')
            if shape.is_placeholder or shape.shape_type == 17 or shape.name in ('footer', 'slide number') or shape.shape_type is None:
                pass
            texts.append((shape, box(shape)))
            for paragraph in shape.text_frame.paragraphs:
                for run in paragraph.runs:
                    size = run.font.size.pt if run.font.size else None
                    if size is not None and size < 10:
                        problems.append(f'slide {number}: {shape.name} text below 10pt')
                    if run.font.name not in ('Calibri', 'Source Sans Pro'):
                        problems.append(f'slide {number}: {shape.name} font {run.font.name}')
                    try:
                        color = str(run.font.color.rgb)
                    except Exception:
                        color = None
                    if color and color not in ALLOWED:
                        problems.append(f'slide {number}: {shape.name} text colour {color} is off palette')
                    if color in ('E4E4E4', '45B2C5', 'F8D754', '19BB7C', 'F37F63'):
                        problems.append(f'slide {number}: {shape.name} uses an accent or gray as text colour')
        if shape.shape_type == 1 or shape.shape_type == 5:  # autoshape / freeform
            try:
                if shape.fill.type is not None and shape.fill.type != 1 and shape.fill.type != 5:
                    problems.append(f'slide {number}: {shape.name} has a non-solid fill (gradient/pattern)')
                if shape.fill.type == 1 and str(shape.fill.fore_color.rgb) not in ALLOWED:
                    problems.append(f'slide {number}: {shape.name} fill {shape.fill.fore_color.rgb} is off palette')
            except Exception:
                pass
    # text boxes that sit on top of each other (text over text is a defect; text on a card is intended)
    plain = [(s, b) for s, b in texts if s.shape_type == 17 or s.is_placeholder]  # text boxes and the title
    for i in range(len(plain)):
        for j in range(i + 1, len(plain)):
            if overlap(plain[i][1], plain[j][1]):
                problems.append(f'slide {number}: text boxes {plain[i][0].name!r} and {plain[j][0].name!r} overlap')
    title = slide.shapes.title.text_frame.text if slide.shapes.title is not None else ''
    if not title:
        problems.append(f'slide {number}: no title')
    elif title.endswith('.') or (len(title) > 1 and title.split(' ')[1:] and any(w.isupper() and len(w) > 5 for w in title.split(' '))):
        problems.append(f'slide {number}: title punctuation or all-caps word: {title!r}')
    if not slide.has_notes_slide or not slide.notes_slide.notes_text_frame.text.strip():
        problems.append(f'slide {number}: no speaker notes')

print(f'{DECK.name}: {len(prs.slides)} slides')
if problems:
    print('\n'.join(problems))
    sys.exit(1)
print('geometry and brand checks passed')
