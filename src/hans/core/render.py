import re
import shutil
import sys
import mdv
import mdv.markdownviewer as mdv_module
from pygments import highlight
from pygments.formatters import Terminal256Formatter
from pygments.lexers import TextLexer, get_lexer_by_name
from pygments.util import ClassNotFound
from hans.core.ui import DK_GREY, COL_END

def split_table_cells(line: str) -> list[str]:
  """Split a markdown table row into its cells, respecting escaped pipes."""
  line = line.strip()
  cells = re.split(r'(?<!\\)\|', line)
  # the outer pipes produce empty cells at each end, which are not real columns
  if line.startswith('|'):
    cells = cells[1:]
  if line.endswith('|') and len(cells) > 1:
    cells = cells[:-1]
  return [cell.strip().replace('\\|', '|') for cell in cells]


def strip_emphasis(cell: str) -> str:
  """Remove any emphasis markers wrapping a whole cell.
  The first column of a table is often bold, so this needs to be stripped to avoid
  us adding double emphasis later.
  """
  cell = cell.strip()
  for marker in ('***', '**', '*', '__', '_'):
    while len(cell) > 2 * len(marker) and cell.startswith(marker) and cell.endswith(marker):
      cell = cell[len(marker):-len(marker)].strip()
  return cell


def is_table_alignment_row(line: str) -> bool:
  """Check for the |---|:--:| second line of a markdown table."""
  line = line.strip()
  return line.startswith('|') and '-' in line and re.fullmatch(r'[\s|:-]+', line) is not None


def transpose_table(table_lines: list[str], width: int) -> list[str]:
  """Rewrite a markdown table into a transpose form, if it is too wide for the terminal.
  Each row is rewritten into several lines containing that row's content. The first line 
  becomes a heading (the first cell in the row), followed by a labelled list of the remaining
  cells. Tables that already fit the terminal width are returned as is.
  """
  headers = [strip_emphasis(cell) for cell in split_table_cells(table_lines[0])]
  rows = [[strip_emphasis(cell) for cell in split_table_cells(line)] for line in table_lines[2:]]
  if len(headers) < 2 or not rows:
    return table_lines

  # ragged rows are padded so every row lines up with the headers
  rows = [row + [''] * (len(headers) - len(row)) for row in rows]

  # mdv indents by 2 and separates columns by 2, so that is the narrowest it could draw
  columns = [max(len(row[i]) for row in [headers] + rows) for i in range(len(headers))]
  if sum(columns) + 2 * len(headers) <= width:
    return table_lines

  records = []
  for row in rows:
    records.append(f'**{row[0]}**' if row[0] else '**—**')
    records.append('')
    for label, cell in zip(headers[1:], row[1:]):
      if cell:
        records.append(f'- **{label}:** {cell}')
    records.append('')
  return records

def transform_wide_tables(text: str, width: int) -> str:
  """Transform any markdown table that is too wide for the terminal, so that mdv doesn't split the
  table into unreadable rows. Replaces each table row with a transposed equivalent over multiple lines.
  """
  lines = text.split('\n')
  output = []
  in_fence = False
  index = 0
  while index < len(lines):
    line = lines[index]
    if line.lstrip().startswith('```'):
      in_fence = not in_fence
    # a table is a header row followed by an alignment row, then its body
    elif not in_fence and line.strip().startswith('|') \
        and index + 1 < len(lines) and is_table_alignment_row(lines[index + 1]):
      end = index
      while end < len(lines) and lines[end].strip().startswith('|'):
        end += 1
      output.extend(transpose_table(lines[index:end], width))
      index = end
      continue
    output.append(line)
    index += 1
  return '\n'.join(output)

# mdv prefixes code lines with '| ' and uses its own theme colours. Instead, drop the prefix and
# highlight code with a pygments style.
CODE_STYLE = 'monokai'
CODE_FORMATTER = Terminal256Formatter(style=CODE_STYLE)

DIFF_LANGS = {'diff', 'patch', 'udiff'}

def looks_like_diff(raw_code: str) -> bool:
  """Pygments can't guess diffs that lack git/---/+++ headers, so use a simple check."""
  lines = [line for line in raw_code.split('\n') if line.strip()]
  changes = sum(1 for line in lines if line[0] in '+-' and not line.startswith(('---', '+++')))
  return changes > 0 and all(line[0] in '+- @\\' or line.startswith('diff ') for line in lines)

def highlight_code(raw_code: str, lang: str | None = None) -> str:
  lexer = None
  lang = (lang or '').removeprefix('language-').lower()
  if lang in DIFF_LANGS:
    lexer = get_lexer_by_name('diff')
  elif lang:
    try:
      lexer = get_lexer_by_name(lang)
    except ClassNotFound:
      pass
  if lexer is None and looks_like_diff(raw_code):
    lexer = get_lexer_by_name('diff')
  if lexer is None:
    # no guessing: it misfires on command output and other plain text
    lexer = TextLexer()
  return highlight(raw_code, lexer, CODE_FORMATTER).rstrip('\n')

mdv_module.code_pref = ''
mdv_module.style_ansi = highlight_code

# mdv colours **strong**, *emphasis* and `inline code` by changing the text colour. Use ANSI attributes instead:
# bold, italic, and white text on a grey background for inline code.
INLINE_CODE_BG = 238  # 256-colour ANSI code for the inline code background
INLINE_CODE_FG = 231
_mdv_col = mdv_module.col

def _col_with_styles(s, c, bg=0, no_reset=0):
  m = mdv_module
  s = s.replace(m.stng_start, '\033[1m').replace(m.stng_end, '\033[22m')
  s = s.replace(m.emph_start, '\033[3m').replace(m.emph_end, '\033[23m')
  # code ends by restoring the default background and the surrounding text colour
  s = s.replace(m.code_start, f'\033[48;5;{INLINE_CODE_BG}m\033[38;5;{INLINE_CODE_FG}m')
  s = s.replace(m.code_end, f'\033[49m\033[38;5;{c}m')
  return _mdv_col(s, c, bg, no_reset)

mdv_module.col = _col_with_styles

def render_markdown(text: str) -> str:
  """Convert markdown to ANSI."""
  width = shutil.get_terminal_size((80, 24)).columns
  text = transform_wide_tables(text, width)
  return mdv.main(text, cols=width, theme='963.4449') #theme='757.2295'


def split_markdown_blocks(text: str) -> tuple[list[str], str]:
  """Splits off the completed markdown blocks so they can be rendered.

  Returns list of complete blocks, along with the trailing remainder of text that is still in progress.
  A block ends with a blank line, unless it is within fenced code block.
  The last line is never treated as a boundary, as it may be mid-paragraph with more text yet to arrive.
  """
  lines = text.split('\n')
  blocks = []
  current = []
  in_fence = False
  consumed = 0
  for index, line in enumerate(lines):
    closes_fence = False
    if line.lstrip().startswith('```'):
      in_fence = not in_fence
      closes_fence = not in_fence
    current.append(line)
    # if not fenced code block and line is blank or closes a code block, and not last line
    if not in_fence and (closes_fence or line.strip() == '') and index < len(lines) - 1:
      # then this is end of block
      block = '\n'.join(current).strip()
      if block:
        blocks.append(block)
      current = []
      consumed = index + 1
  return blocks, '\n'.join(lines[consumed:])

def has_open_fence(text: str) -> bool:
  return sum(1 for line in text.split('\n') if line.lstrip().startswith('```')) % 2 == 1


class StreamPrinter:
  """Prints text deltas as they arrive. Each time a markdown block is completed its
  raw text is erased and replaced with the rendered version, so the response is
  formatted progressively as it streams in.
  """
  def __init__(self):
    # the raw text currently on screen, below the last rendered output
    self.live = ''
    # answer text that has not been rendered yet
    self.pending = ''
    # set once some text is received
    self.started = False
    # set once some text is rendered
    self.rendered = False
    # set if the live region grows too tall to erase. if set we will only show raw text
    self.raw_only = False
    # set while an unfinished code block is still streaming in. if set we show a placeholder, to be replaced when it fully arrives
    self.held = False

  def _write(self, ansi_text: str, plain_text: str):
    self.live += plain_text
    sys.stdout.write(ansi_text)
    sys.stdout.flush()

  def _erase_live(self) -> bool:
    # erase the raw text written since the last rendered output
    if not self.live:
      return True

    width, height = shutil.get_terminal_size((80, 24))
    # count screen lines, accounting for wrapping of long lines
    lines = sum(max(1, -(-len(line) // width)) for line in self.live.split('\n'))
    if lines >= height:
      # too tall to erase reliably, so leave the raw text in place from here on
      self.raw_only = True
      return False

    sys.stdout.write('\r')
    if lines > 1:
      sys.stdout.write(f'\033[{lines - 1}A')
    sys.stdout.write('\033[J')
    self.live = ''
    return True

  def _commit_live(self):
    # keep what is on screen, but stop treating it as erasable
    if self.live and not self.live.endswith('\n'):
      sys.stdout.write('\n')
    self.live = ''

  def _render(self, blocks: list[str], remainder: str):
    if not blocks or not self._erase_live():
      return
    for block in blocks:
      sys.stdout.write(render_markdown(block).rstrip('\n') + '\n')
    self.rendered = True
    self.held = False
    self.pending = remainder
    # re-print the tail that is not yet a complete block
    self._write(remainder, remainder)

  def _hold(self, blocks: list[str], remainder: str) -> bool:
    # the tail is an unfinished code block: render any completed blocks, then show a placeholder instead of its raw text
    if not self._erase_live():
      return False
    for block in blocks:
      sys.stdout.write(render_markdown(block).rstrip('\n') + '\n')
    if blocks:
      self.rendered = True
    self.pending = remainder
    # show placeholder text while code block is still streaming in
    codePlaceholderText = '… code'
    self._write(f'{DK_GREY}{codePlaceholderText}{COL_END}', codePlaceholderText)
    self.held = True
    return True

  def on_reasoning(self, delta: str):
    # reasoning is only shown while we wait for the answer, so stop once it starts
    if self.raw_only or self.started:
      return
    self._write(f'{DK_GREY}{delta}{COL_END}', delta)

  def on_text(self, delta: str):
    if not self.started:
      # keep any reasoning on screen, separated from the answer that follows it
      self.started = True
      if self.live:
        self._commit_live()
        sys.stdout.write('\n')
    self.pending += delta
    if self.raw_only:
      self._write(delta, delta)
      return
    blocks, remainder = split_markdown_blocks(self.pending)
    if has_open_fence(remainder):
      if blocks or not self.held:
        if not self._hold(blocks, remainder):
          self.raw_only = True
          self._write(delta, delta)
    elif self.held:
      # the code block is complete, so replace the placeholder with the rendered output
      self._render(blocks, remainder)
    else:
      self._write(delta, delta)
      self._render(blocks, remainder)

  def finish(self):
    # render whatever is left once the response is complete
    if self.raw_only:
      sys.stdout.write('\n')
    else:
      if self.pending.strip():
        self._render([self.pending.strip()], '')
      elif self.live:
        # nothing to render, so just keep whatever reasoning is on screen
        self._commit_live()
      elif not self.rendered:
        # nothing was rendered at all so leave stdout alone
        return
      # leave a gap before whatever will be printed next
      sys.stdout.write('\n')
    sys.stdout.flush()
