from hans.core import render


def test_wide_table_is_transposed():
  table = '| name | description |\n|---|---|\n| a | ' + 'long text ' * 10 + '|'
  out = render.transform_wide_tables(table, 20)
  assert '|---|---|' not in out
  assert 'long text' in out


def test_tables_inside_code_fences_are_untouched():
  text = '```\n| a | b |\n|---|---|\n| 1 | 2 |\n```'
  assert render.transform_wide_tables(text, 5) == text


def test_split_markdown_blocks_keeps_last_line_pending():
  blocks, rest = render.split_markdown_blocks('first\n\nsecond\n\nthird')
  assert blocks == ['first', 'second']
  assert rest == 'third'


def test_split_markdown_blocks_keeps_code_fence_together():
  blocks, rest = render.split_markdown_blocks('```py\na = 1\n\nb = 2\n```\nafter')
  assert blocks == ['```py\na = 1\n\nb = 2\n```']
  assert rest == 'after'


def test_has_open_fence():
  assert render.has_open_fence('```py\nx = 1')
  assert not render.has_open_fence('```py\nx = 1\n```')
