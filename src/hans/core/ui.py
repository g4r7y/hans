# The system prompt asks for this stop character at the end of each answer, so we can detect truncation.
# Only needed for llama models, this behaviour needs to be enabled for the model by setting "stopChar":true in providers.json
STOP_CHAR = '⏎'

WHITE     = '\033[37m'
BR_WHITE  = '\033[97m'
GREEN     = '\033[32m'
BR_GREEN  = '\033[92m'
YELLOW    = '\033[33m'
BR_YELLOW = '\033[93m'
BLUE      = '\033[34m'
BR_BLUE   = '\033[94m'
MAGENTA   = '\033[35m'
BR_MAGENTA= '\033[95m'
CYAN      = '\033[36m'
BR_CYAN   = '\033[96m'
RED       = '\033[31m'
DK_GREY   = '\033[90m'
COL_END   = '\033[0m'
