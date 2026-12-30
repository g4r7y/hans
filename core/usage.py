USAGE_KEYS = ('prompt', 'completion', 'total', 'cached', 'reasoning', 'requests', 'unreported')

def new_usage() -> dict[str, int]:
  return dict.fromkeys(USAGE_KEYS, 0)

def sum_usage(usages) -> dict[str, int]:
  total = new_usage()
  for u in usages:
    for key in USAGE_KEYS:
      total[key] += u[key]
  return total
