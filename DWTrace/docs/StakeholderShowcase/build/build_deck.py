"""Builds DWTrace_Stakeholder_Deck.pptx (GE HealthCare brand defaults). Regenerate with:  python build_deck.py

Every figure on the slides is measured from the local checkout (see ../UNDERSTANDING.md, "Numbers and where they come from").
A text-fit check runs at build time because LibreOffice is not available here to render the slides.
"""
import sys
from pathlib import Path
from PIL import ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

OUT = Path(__file__).resolve().parent.parent / 'DWTrace_Stakeholder_Deck.pptx'
FONT = 'Calibri'  # brand fallback for Source Sans Pro; change here to switch
FONT_FILES = {False: 'C:/Windows/Fonts/calibri.ttf', True: 'C:/Windows/Fonts/calibrib.ttf'}

PURPLE, TURQUOISE, YELLOW, GREEN, CORAL = '6022A6', '45B2C5', 'F8D754', '19BB7C', 'F37F63'
WHITE, GRAY, BLACK = 'FFFFFF', 'E4E4E4', '000000'
# text colour that is allowed on each fill: white on purple/black, black on accents and gray
INK = {PURPLE: WHITE, BLACK: WHITE, TURQUOISE: BLACK, YELLOW: BLACK, GREEN: BLACK, CORAL: BLACK, GRAY: BLACK, WHITE: BLACK}

W, H = 13.333, 7.5
MARGIN = 0.6
FITS = []  # (slide, name, text, width_in, height_in, size, bold)


def rgb(hex_):
    return RGBColor.from_string(hex_)


def measure(text, size, bold):
    font = ImageFont.truetype(FONT_FILES[bold], int(size * 10))
    return font.getlength(text) / 10  # points


def lines_needed(text, size, bold, width_pt):
    total = 0
    for paragraph in text.split('\n'):
        words, line, count = paragraph.split(' '), '', 1
        for word in words:
            trial = (line + ' ' + word).strip()
            if measure(trial, size, bold) <= width_pt or not line:
                line = trial
            else:
                count += 1
                line = word
        total += count
    return total


class Deck:
    def __init__(self):
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = Inches(W), Inches(H)
        self.layout = self.prs.slide_layouts[5]  # Title Only: keeps a real title placeholder for accessibility and outline
        self.count = 0
        self.problems = []

    # ---- slide frame
    def slide(self, title, notes, dark=False, section=None):
        s = self.prs.slides.add_slide(self.layout)
        self.count += 1
        s.background.fill.solid()
        s.background.fill.fore_color.rgb = rgb(PURPLE if dark else WHITE)
        t = s.shapes.title
        t.left, t.top, t.width, t.height = Inches(MARGIN), Inches(0.45), Inches(W - 2 * MARGIN), Inches(1.3)
        tf = t.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.TOP
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.LEFT
        r = p.add_run()
        r.text = title
        self.style(r, 36, True, WHITE if dark else BLACK)
        FITS.append((self.count, 'title', title, W - 2 * MARGIN, 1.3, 36, True))
        s.notes_slide.notes_text_frame.text = notes
        if not dark:
            self.text(s, 'DWTrace · stakeholder overview', MARGIN, H - 0.45, 5, 0.3, 11, name='footer')
            self.text(s, str(self.count), W - MARGIN - 0.6, H - 0.45, 0.6, 0.3, 11, align=PP_ALIGN.RIGHT, name='slide number')
        return s

    @staticmethod
    def style(run, size, bold, color):
        run.font.name = FONT
        run.font.size = Pt(size)
        run.font.bold = bold
        run.font.color.rgb = rgb(color)

    # ---- primitives
    def text(self, slide, text, x, y, w, h, size=16, bold=False, color=BLACK, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP,
             name='text', margin=0.0):
        box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        box.name = name
        self._fill_text(box, text, size, bold, color, align, anchor, margin)
        FITS.append((self.count, name, text, w - 2 * margin, h - 2 * margin, size, bold))
        return box

    def _fill_text(self, shape, text, size, bold, color, align, anchor, margin):
        tf = shape.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = anchor
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Inches(margin)
        for i, line in enumerate(text.split('\n')):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.alignment = align
            r = p.add_run()
            r.text = line
            self.style(r, size, bold, color)

    def card(self, slide, x, y, w, h, fill=GRAY, shape=MSO_SHAPE.ROUNDED_RECTANGLE, name='card', radius=0.06):
        s = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
        s.name = name
        s.fill.solid()
        s.fill.fore_color.rgb = rgb(fill)
        s.line.fill.background()
        s.shadow.inherit = False
        if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
            s.adjustments[0] = radius
        return s

    def labelled(self, slide, x, y, w, h, text, fill, size=14, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.MIDDLE,
                 name='label', margin=0.12, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.12):
        s = self.card(slide, x, y, w, h, fill, shape, name, radius)
        self._fill_text(s, text, size, bold, INK[fill], align, anchor, margin)
        FITS.append((self.count, name, text, w - 2 * margin, h - 2 * margin, size, bold))
        return s

    def badge(self, slide, x, y, d, text, fill, size=18):
        s = self.card(slide, x, y, d, d, fill, MSO_SHAPE.OVAL, 'badge')
        self._fill_text(s, text, size, True, INK[fill], PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE, 0)
        return s

    def arrow(self, slide, x, y, w, h, fill=GRAY, direction='right'):
        shape = {'right': MSO_SHAPE.RIGHT_ARROW, 'down': MSO_SHAPE.DOWN_ARROW}[direction]
        return self.card(slide, x, y, w, h, fill, shape, 'arrow')

    def check(self):
        bad = []
        for slide, name, text, w, h, size, bold in FITS:
            needed = lines_needed(text, size, bold, w * 72) * size * 1.2 / 72
            if needed > h + 0.01:
                bad.append(f'slide {slide} [{name}] needs {needed:.2f}in but has {h:.2f}in: {text[:60]!r}')
        return bad


def build():
    d = Deck()

    # 1 ------------------------------------------------------------------ title
    s = d.slide('DWTrace: see which DICOM tags DoseWatch uses, and where',
                'Open with the idea: DoseWatch turns DICOM objects into dose results through many steps. DWTrace lets anyone follow one '
                'study through those steps and see, for each tag, whether it was configured, stored or actually read. '
                'Everything shown comes from the local dictionary, the DoseWatch source, the database and a small runtime agent. '
                'Time: about 20 minutes with questions.', dark=True)
    d.text(s, 'From ingestion to result, with evidence that says what is configured, stored or observed', MARGIN, 2.2, 7.4, 1.2, 24,
           color=WHITE, name='subtitle')
    d.text(s, 'Stakeholder overview · October 2026', MARGIN, 6.3, 6, 0.4, 16, color=WHITE, name='date')
    # abstract trace motif: six nodes joined by a line
    for i, fill in enumerate([TURQUOISE, GREEN, YELLOW, CORAL, TURQUOISE, WHITE]):
        cx = 8.6 + (i % 3) * 1.45
        cy = 2.0 + (i // 3) * 1.9 + (0.35 if i % 3 == 1 else 0)
        d.card(s, cx, cy, 0.95, 0.95, fill, MSO_SHAPE.OVAL, 'node')
    d.card(s, 8.6 + 0.95, 2.0 + 0.475 + 0.35 - 0.02, 0.5, 0.04, WHITE, MSO_SHAPE.RECTANGLE, 'link')
    d.card(s, 8.6 + 1.45 + 0.95, 2.0 + 0.475 + 0.35 - 0.02, 0.5, 0.04, WHITE, MSO_SHAPE.RECTANGLE, 'link')
    d.card(s, 8.6 + 0.95, 3.9 + 0.475 + 0.35 - 0.02, 0.5, 0.04, WHITE, MSO_SHAPE.RECTANGLE, 'link')
    d.card(s, 8.6 + 1.45 + 0.95, 3.9 + 0.475 + 0.35 - 0.02, 0.5, 0.04, WHITE, MSO_SHAPE.RECTANGLE, 'link')

    # 2 ------------------------------------------------------------------ the questions
    s = d.slide('Three questions that have no single place to answer them today',
                'These are the questions support, development and customers ask. The answer exists, but it is spread across the translator '
                'dictionary, the Java source, the database and the logs. Ask the room which one they have asked recently.')
    cards = [('1', 'Which DICOM tags did DoseWatch use for this study?',
              'Today: read translator rules in the dictionary, then the Java source, then the stored DICOM.'),
             ('2', 'Why is a result missing or a value empty?',
              'Today: compare rules, the payload, algorithm code and logs by hand.'),
             ('3', 'What happened to an object that never showed up?',
              'Today: check the listener queue, processing states and logs separately.')]
    for i, (n, q, a) in enumerate(cards):
        x = MARGIN + i * 4.1
        d.card(s, x, 2.1, 3.85, 4.4, GRAY, name='question card')
        d.badge(s, x + 0.3, 2.4, 0.7, n, PURPLE, 24)
        d.text(s, q, x + 0.3, 3.35, 3.25, 1.5, 22, True, name='question')
        d.text(s, a, x + 0.3, 5.0, 3.25, 1.4, 16, name='answer today')

    # 3 ------------------------------------------------------------------ four sources
    s = d.slide('DWTrace joins four sources into one study view',
                'This is the core idea. Each source answers part of the question. The dictionary says what should happen, the source code says '
                'what can happen, the database says what was stored, and the runtime agent says what did happen. DWTrace keeps them separate '
                'and labelled, so a rule is never mistaken for an event.')
    sources = [('Translator dictionary', '452 translators, 10,535 rules, 1,113 DICOM and SR paths', TURQUOISE),
               ('DoseWatch source code', '21 calculation families, 4,895 log statements', TURQUOISE),
               ('Database', 'Studies, messages, stored DICOM, processing states', GREEN),
               ('Runtime agent', 'Tag reads and ingestion decisions as they happen', PURPLE)]
    for i, (name, detail, fill) in enumerate(sources):
        y = 1.95 + i * 1.18
        d.labelled(s, MARGIN, y, 5.0, 1.04, name + '\n' + detail, fill, 15, False, name='source')
    d.arrow(s, 5.8, 3.85, 0.7, 0.6)
    d.labelled(s, 6.65, 3.2, 2.5, 1.9, 'DWTrace', PURPLE, 28, True, PP_ALIGN.CENTER, name='dwtrace')
    d.arrow(s, 9.3, 3.85, 0.7, 0.6)
    outputs = ['Tags used by a study', 'Translator selection', 'Ingestion outcome', 'Matching log lines']
    d.card(s, 10.15, 1.95, 2.58, 4.65, GRAY, name='results card')
    d.text(s, 'One study view', 10.35, 2.1, 2.3, 0.4, 16, True, name='results title')
    for i, o in enumerate(outputs):
        d.text(s, o, 10.35, 2.75 + i * 0.95, 2.25, 0.8, 16, name='result')

    # 4 ------------------------------------------------------------------ journey
    s = d.slide('One trace from ingestion to result',
                'Walk left to right. For each stage the card says what DWTrace shows and which kind of evidence backs it. Stages 1 to 3 are '
                'where objects can be refused, filtered or deferred. Stage 4 is translation, where rules read tags. Stage 5 is the dose '
                'calculations. Stage 6 is the stored results. Ingestion and translation evidence from the running system needs the agent.')
    stages = [('Ingestion', 'Objects queued, refused at the storage limit, deferred', 'Observed', PURPLE),
              ('Filtering', 'Discarded, duplicate or ignored, with the reason', 'Stored', GREEN),
              ('Storage', 'Which tags are retained; pixel data kept or dropped', 'Stored', GREEN),
              ('Translation', 'Which translator, which rules, which tag paths', 'Configured', TURQUOISE),
              ('Computation', 'Which calculation families reference each tag', 'Configured', TURQUOISE),
              ('Results', 'Stored dose results for the study', 'Stored', GREEN)]
    cw, gap = 1.9, 0.146
    for i, (name, detail, label, fill) in enumerate(stages):
        x = MARGIN + i * (cw + gap)
        d.badge(s, x + 0.1, 2.0, 0.6, str(i + 1), PURPLE, 20)
        d.card(s, x, 2.8, cw, 3.55, GRAY, name='stage card')
        d.text(s, name, x + 0.15, 2.95, cw - 0.3, 0.45, 18, True, name='stage name')
        d.text(s, detail, x + 0.15, 3.5, cw - 0.3, 1.9, 14, name='stage detail')
        d.labelled(s, x + 0.15, 5.65, cw - 0.3, 0.45, label, fill, 13, True, PP_ALIGN.CENTER, name='evidence chip', margin=0.04)

    # 5 ------------------------------------------------------------------ evidence
    s = d.slide('Presence is not use: every row carries an evidence label',
                'This is what makes DWTrace trustworthy. A tag being in a file does not mean it was used. A rule existing does not mean it ran. '
                'DWTrace shows four labels and never turns a gap into a zero. Unknown means no evidence either way.')
    labels = [('Configured', 'A rule or source code says it should be read', TURQUOISE),
              ('Stored', 'The value or state is in a database row or payload', GREEN),
              ('Observed at runtime', 'The running code read it, recorded by the agent', PURPLE),
              ('Unknown', 'No evidence either way; never shown as zero', GRAY)]
    for i, (name, detail, fill) in enumerate(labels):
        x = MARGIN + i * 3.06
        d.card(s, x, 2.1, 2.9, 3.3, fill, name='evidence card')
        d.text(s, name, x + 0.25, 2.4, 2.4, 0.9, 24, True, INK[fill], name='evidence name')
        d.text(s, detail, x + 0.25, 3.5, 2.4, 1.7, 17, False, INK[fill], name='evidence detail')
    d.text(s, 'Example: a tag can be Configured and Stored but still have no read event. DWTrace shows exactly that, instead of implying it was used.',
           MARGIN, 5.8, 12.1, 0.8, 18, name='evidence example')

    # 6 ------------------------------------------------------------------ capabilities
    s = d.slide('What you can do with it',
                'Six capabilities. The first is the one most people will use: select a study and see every stored tag joined to its rules, '
                'fields, algorithms and storage columns. The runtime agent adds the observed layer on top.')
    caps = [('Trace a whole study', 'Every stored tag joined to its rules, fields, algorithms and storage columns'),
            ('See translator selection', 'Which translators could apply to a device, and why it can be ambiguous'),
            ('See tags actually read', 'The agent records which tags the running code resolved'),
            ('Read the ingestion outcome', 'Accepted, discarded or unknown, with the reason'),
            ('Find the log lines', 'Log statements tied to the tags and fields they mention'),
            ('Explore calculations', '21 calculation families and the tags they reference')]
    for i, (name, detail) in enumerate(caps):
        x = MARGIN + (i % 3) * 4.1
        y = 2.0 + (i // 3) * 2.35
        d.card(s, x, y, 3.85, 2.15, GRAY, name='capability card')
        d.badge(s, x + 0.25, y + 0.3, 0.55, str(i + 1), PURPLE, 18)
        d.text(s, name, x + 0.95, y + 0.2, 2.75, 0.75, 19, True, anchor=MSO_ANCHOR.MIDDLE, name='capability name')
        d.text(s, detail, x + 0.25, y + 1.0, 3.35, 1.05, 15, name='capability detail')

    # 6b ----------------------------------------------------------------- guided investigation
    s = d.slide('From a question to a shareable answer',
                'This is the part end users will feel. Open the Investigate tab, pick a study, and the first thing on screen is a short list of what to '
                'look at first. Ask why a tag or value is missing and get a step-by-step answer. Compare two studies. See which translators a tag reaches '
                'before you change a rule. Export the result as a ticket note or a customer report. No database yet? The demo study lets anyone try all of it.')
    steps = [('What to look at first', 'A short, ranked list of issues with the reason and the next step'),
             ('Why is this missing?', 'A step-by-step answer: rule, payload, runtime read, calculations, storage'),
             ('Compare two studies', 'The differences in translators, tags, rules and outcomes'),
             ('Check a tag\'s reach', 'Which translators, calculations and columns a tag affects'),
             ('Share the result', 'CSV, a ticket note, or a customer-safe report'),
             ('Try it without a database', 'A synthetic demo study using a real translator')]
    for i, (name, detail) in enumerate(steps):
        x = MARGIN + (i % 3) * 4.1
        y = 2.0 + (i // 3) * 2.35
        d.card(s, x, y, 3.85, 2.15, GRAY, name='investigate card')
        d.badge(s, x + 0.25, y + 0.3, 0.55, str(i + 1), PURPLE, 18)
        d.text(s, name, x + 0.95, y + 0.2, 2.75, 0.75, 19, True, anchor=MSO_ANCHOR.MIDDLE, name='investigate name')
        d.text(s, detail, x + 0.25, y + 1.0, 3.35, 1.05, 15, name='investigate detail')

    # 7 ------------------------------------------------------------------ scale
    s = d.slide('The scale it works at',
                'These counts were measured from the local dictionary and source checkout in October 2026. They show the size of what a person '
                'would otherwise search by hand. They are inventories, not usage counts.')
    stats = [('452', 'translators'), ('10,535', 'translator rules'), ('1,113', 'DICOM and SR paths'),
             ('2,092', 'device configurations'), ('4,895', 'log statements indexed'), ('21', 'calculation families')]
    for i, (num, label) in enumerate(stats):
        x = MARGIN + (i % 3) * 4.1
        y = 2.05 + (i // 3) * 2.2
        d.card(s, x, y, 3.85, 1.95, GRAY, name='stat card')
        d.text(s, num, x + 0.3, y + 0.2, 3.3, 1.0, 54, True, PURPLE, name='stat number')
        d.text(s, label, x + 0.3, y + 1.3, 3.3, 0.5, 18, name='stat label')
    d.text(s, 'Inventories from the local dictionary and source checkout, not production usage counts.', MARGIN, 6.55, 9, 0.4, 12, name='source note')

    # 8 ------------------------------------------------------------------ worked example
    s = d.slide('A worked example: from rule to observed read',
                'This comes from a real run of the actual translator class with a synthetic DICOM file, so no patient data. Series number is '
                'configured, present and read. The absent tag is configured and read but empty because it is not in the file. That second row '
                'is the kind of insight that was hard to get before: it explains an empty value.')
    cols = [('Tag', 2.7), ('Configured rule', 2.3), ('In stored payload', 2.3), ('Read at runtime', 2.3), ('What it tells you', 2.5)]
    rows = [('Series number\n(0020,0011)', 'Yes', 'Yes', 'Read, found', 'Used as configured', [TURQUOISE, GREEN, PURPLE, GRAY]),
            ('Absent tag\n(0018,9999)', 'Yes', 'No', 'Read, empty', 'Configured but missing from the file: explains an empty value',
             [TURQUOISE, GRAY, PURPLE, CORAL])]
    x = MARGIN
    for name, wcol in cols:
        d.text(s, name, x + 0.1, 2.0, wcol - 0.2, 0.4, 14, True, name='column heading')
        x += wcol + 0.0
    for r, row in enumerate(rows):
        y = 2.55 + r * 1.75
        d.card(s, MARGIN, y, 12.1, 1.6, GRAY, name='row card')
        d.text(s, row[0], MARGIN + 0.1, y + 0.3, 2.5, 1.0, 17, True, name='row tag')
        x = MARGIN + 2.7
        for k in range(1, 5):
            wcol = cols[k][1]
            fill = row[5][k - 1]
            d.labelled(s, x + 0.1, y + 0.3, wcol - 0.3, 1.0, row[k], fill, 15 if k < 4 else 14, k < 4, name='cell', margin=0.08)
            x += wcol
    d.text(s, 'Run on the real translator class with a synthetic file. No patient data.', MARGIN, 6.4, 9, 0.4, 12, name='source note')

    # 9 ------------------------------------------------------------------ architecture
    s = d.slide('The runtime part changes no DoseWatch code',
                'The agent is a small Java file attached when DoseWatch starts. It inserts recording calls into specific methods when their '
                'classes load. It writes small text files with metadata only. DWTrace reads those files. If the agent fails, DoseWatch keeps '
                'running. If the flags are off, nothing is installed.')
    d.card(s, MARGIN, 1.95, 4.0, 3.0, GRAY, name='host card')
    d.text(s, 'DoseWatch JVMs', MARGIN + 0.25, 2.1, 3.5, 0.4, 16, True, name='host title')
    for i, n in enumerate(['Translator host', 'SerphyLink', 'dicom-listener']):
        d.labelled(s, MARGIN + 0.25, 2.65 + i * 0.7, 3.5, 0.58, n, WHITE, 15, name='host item', margin=0.15)
    d.labelled(s, MARGIN + 0.25, 4.45, 3.5, 0.4, 'DWTrace agent attached with -javaagent', PURPLE, 12, True, name='agent chip', margin=0.05)
    d.arrow(s, 4.8, 3.2, 0.7, 0.55)
    d.card(s, 5.6, 1.95, 2.9, 3.0, GRAY, name='events card')
    d.text(s, 'Event files', 5.85, 2.1, 2.4, 0.4, 16, True, name='events title')
    d.text(s, 'JSON lines\nMetadata only\nHashed identifiers\nNo DICOM values', 5.85, 2.7, 2.4, 1.9, 16, name='events detail')
    d.arrow(s, 8.6, 3.2, 0.7, 0.55)
    d.card(s, 9.4, 1.95, 3.3, 3.0, GRAY, name='dwtrace card')
    d.text(s, 'DWTrace', 9.65, 2.1, 2.8, 0.4, 16, True, name='dwtrace title')
    d.text(s, 'Reads the files\nLabels each tag\nShows the study trace\nReports coverage', 9.65, 2.7, 2.8, 1.9, 16, name='dwtrace detail')
    chips = ['Off by default', 'No DICOM values', 'Hashed identifiers', 'Drops rather than blocks', 'A failure never stops DoseWatch', 'No DoseWatch code change']
    for i, c in enumerate(chips):
        d.labelled(s, MARGIN + (i % 3) * 4.1, 5.35 + (i // 3) * 0.65, 3.85, 0.5, c, GREEN, 15, True,
                   PP_ALIGN.CENTER, name='safety chip', margin=0.08)

    # 10 ----------------------------------------------------------------- audiences
    s = d.slide('Who it helps',
                'Different people ask different questions. Support gets a faster path to the cause. Developers see the reach of a change. '
                'Clinical applications can see which tags feed which calculation per device. Quality teams get labelled evidence. '
                'Customers can be shown what data is used, in a view that hides internal detail. These are intended uses to confirm in the pilot.')
    people = [('Support and service engineers', 'Ask why a value is missing and get the rule, the payload and the read in one place'),
              ('Developers and testers', 'See which tags, translators and logs a change touches before it ships'),
              ('Clinical applications', 'See which tags feed each dose calculation, by device and vendor'),
              ('Quality and regulatory', 'Labels separate what was configured from what happened'),
              ('Customers', 'A customer view explains what data DoseWatch uses, without internal detail')]
    for i, (who, what) in enumerate(people):
        y = 1.95 + i * 0.93
        d.card(s, MARGIN, y, 12.1, 0.82, GRAY, name='audience row')
        d.badge(s, MARGIN + 0.2, y + 0.14, 0.54, str(i + 1), PURPLE, 16)
        d.text(s, who, MARGIN + 1.0, y + 0.1, 3.7, 0.62, 17, True, anchor=MSO_ANCHOR.MIDDLE, name='audience who')
        d.text(s, what, MARGIN + 4.9, y + 0.1, 7.0, 0.62, 15, anchor=MSO_ANCHOR.MIDDLE, name='audience what')

    # 11 ----------------------------------------------------------------- proven / not yet
    s = d.slide('What is proven, and what is not yet',
                'Be direct here, it builds trust. The tests and the real-class run show the approach works. What has not been done is a run '
                'against a live DoseWatch server. That is exactly what the pilot is for.')
    d.text(s, 'Shown so far', MARGIN, 1.95, 5.8, 0.4, 20, True, name='proven heading')
    proven = ['91 DWTrace tests and 12 agent tests pass', 'Agent run on the real translator class: reads recorded, values unchanged',
              'Read-only run on three real studies in a DoseWatch database; the defects it exposed were fixed',
              'DWTrace reads the agent output and labels tags and ingestion decisions']
    for i, p in enumerate(proven):
        d.labelled(s, MARGIN, 2.5 + i * 1.0, 5.8, 0.88, p, GREEN, 15, name='proven item', margin=0.15)
    d.text(s, 'Not yet done', 6.9, 1.95, 5.8, 0.4, 20, True, name='gaps heading')
    gaps = ['No run on a live DoseWatch server (WildFly, listener) yet', 'SerphyLink and listener hooks checked on stand-ins with the real class names',
            'Refusals inside the external C-STORE library stay unknown', 'Studies from before the agent was attached stay unknown']
    for i, g in enumerate(gaps):
        d.labelled(s, 6.9, 2.5 + i * 1.0, 5.8, 0.88, g, CORAL, 15, name='gap item', margin=0.15)

    # 12 ----------------------------------------------------------------- pilot
    s = d.slide('Proposed pilot: four weeks on a test system',
                'This is a proposal to agree, not a commitment. The point is to measure, not assume. Pick ten real questions the team has had, '
                'time how long they take today, and how long they take with DWTrace, and record whether each answer is backed by evidence. '
                'Decide at the end based on that data.')
    weeks = [('Week 1', 'Attach the agent to a test environment'), ('Week 2', 'Process representative studies from two devices'),
             ('Week 3', 'Answer ten real support questions with and without DWTrace'), ('Week 4', 'Review gaps and decide the next step')]
    for i, (wk, what) in enumerate(weeks):
        x = MARGIN + i * 3.06
        d.badge(s, x, 1.95, 0.7, str(i + 1), PURPLE, 22)
        d.card(s, x, 2.85, 2.9, 1.9, GRAY, name='week card')
        d.text(s, wk, x + 0.2, 3.0, 2.5, 0.4, 18, True, name='week name')
        d.text(s, what, x + 0.2, 3.5, 2.5, 1.2, 15, name='week detail')
    d.text(s, 'What we would measure', MARGIN, 5.0, 5.8, 0.4, 18, True, name='measure heading')
    d.text(s, 'Time to answer · answers backed by evidence · links left unresolved', MARGIN, 5.45, 5.8, 1.0, 16, name='measures')
    d.text(s, 'What we need', 6.9, 5.0, 5.8, 0.4, 18, True, name='needs heading')
    d.text(s, 'A test environment · an owner · ten real questions', 6.9, 5.45, 5.8, 1.0, 16, name='needs')

    # 13 ----------------------------------------------------------------- closing
    s = d.slide('What DWTrace gives you',
                'Close on the three points and ask for the decision: agree the pilot, name an owner and a test environment.', dark=True)
    points = ['One place to ask which tags, which rules and which logs',
              'Evidence you can trust: configured, stored, observed or unknown',
              'A way to start that changes no DoseWatch code']
    for i, p in enumerate(points):
        y = 2.1 + i * 1.3
        d.badge(s, MARGIN, y, 0.8, str(i + 1), [TURQUOISE, YELLOW, GREEN][i], 24)
        d.text(s, p, MARGIN + 1.2, y, 10.5, 0.8, 24, color=WHITE, anchor=MSO_ANCHOR.MIDDLE, name='closing point')
    d.text(s, 'Next step: agree the pilot', MARGIN, 6.2, 10, 0.5, 20, True, color=WHITE, name='next step')

    problems = d.check()
    d.prs.save(OUT)
    return d.count, problems


if __name__ == '__main__':
    n, problems = build()
    print(f'saved {OUT} ({n} slides)')
    if problems:
        print('TEXT DOES NOT FIT:')
        print('\n'.join(problems))
        sys.exit(1)
    print('text-fit check passed')
