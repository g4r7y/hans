from hans.core.usage import new_usage, sum_usage


def test_sum_usage_adds_each_counter():
  a, b = new_usage(), new_usage()
  a['prompt'], a['total'] = 10, 12
  b['prompt'], b['requests'] = 5, 1
  total = sum_usage([a, b])
  assert (total['prompt'], total['total'], total['requests']) == (15, 12, 1)
