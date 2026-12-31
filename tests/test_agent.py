import json

from hans.core import agent, llm, shell, state

class EndOfScript(Exception):
  pass


def tool_turn(*calls):
  tool_calls = [{ 'id': str(i), 'type': 'function', 'function': { 'name': name, 'arguments': json.dumps(args) } }
                for i, (name, args) in enumerate(calls)]
  return ('', '', 'reasoning_content', False, tool_calls, None)


def answer_turn(text, usage=None):
  return (text, '', 'reasoning_content', False, None, usage)


def run_chat(monkeypatch, llm_replies, user_prompts):
  """Drive Chat.start with scripted model replies and user prompts. Returns the chat and the conversations sent to the model."""
  replies = iter(llm_replies)
  sent = []
  def fake_prompt_llm(model, messages, *args, **kwargs):
    sent.append([dict(m) for m in messages])
    return next(replies)
  monkeypatch.setattr(llm, 'prompt_llm', fake_prompt_llm)
  chat = agent.Chat({ 'tools': True, 'stop_char': False, 'ref': 'test/model' })
  prompts = iter(user_prompts)
  class Session:
    def prompt(self):
      try:
        return next(prompts)
      except StopIteration:
        raise EndOfScript()
  chat.session = Session()
  try:
    chat.start('', False)
  except EndOfScript:
    pass
  return chat, sent


def test_plain_answer_is_added_to_history(monkeypatch):
  chat, _ = run_chat(monkeypatch, [answer_turn('hello')], ['hi'])
  assert [m['role'] for m in chat.conversation] == ['system', 'user', 'assistant']
  assert chat.conversation[-1]['content'] == 'hello'


def test_shell_call_is_pruned_and_recorded(monkeypatch, answers):
  answers('y')
  replies = [tool_turn(('hans__run_shell', { 'command': 'echo hi; exit 2' })), answer_turn('Tests failed.'), answer_turn('I ran echo.')]
  chat, sent = run_chat(monkeypatch, replies, ['run it', 'what did you do?'])

  # the model saw the tool result while answering the first prompt
  assert [m['role'] for m in sent[1]] == ['system', 'user', 'assistant', 'tool']
  # afterwards the tool messages are gone, replaced by a note ahead of the answer
  assert [m['role'] for m in chat.conversation] == ['system', 'user', 'assistant', 'user', 'assistant']
  note_and_answer = chat.conversation[2]['content']
  assert note_and_answer.startswith('[Shell commands run for this answer')
  assert 'echo hi; exit 2\n# exit code 2' in note_and_answer
  assert note_and_answer.endswith('Tests failed.')
  # and the note is part of what the model sees on the next turn
  assert 'exit code 2' in sent[2][2]['content']
  assert shell.shell_runs == []


def test_codemode_script_that_errors_after_a_command_still_records_it(monkeypatch, answers):
  monkeypatch.setattr(state, 'codemode', True)
  answers('y')
  code = "call_tool('hans', 'run_shell', {'command': 'echo hi'})\n1 / 0"
  replies = [tool_turn(('execute_code', { 'code': code })), answer_turn('It failed.')]
  chat, _ = run_chat(monkeypatch, replies, ['go'])
  assert [m['role'] for m in chat.conversation] == ['system', 'user', 'assistant']
  content = chat.conversation[2]['content']
  assert 'echo hi\n# exit code 0' in content
  assert content.endswith('It failed.')


def test_codemode_records_successful_code(monkeypatch):
  monkeypatch.setattr(state, 'codemode', True)
  replies = [tool_turn(('execute_code', { 'code': 'x = 40 + 2\nx' })), answer_turn('42')]
  chat, _ = run_chat(monkeypatch, replies, ['go'])
  content = chat.conversation[2]['content']
  assert 'x = 40 + 2' in content and content.endswith('42')


def test_invalid_tool_arguments_are_returned_to_model(monkeypatch):
  bad = ('', '', 'reasoning_content', False, [{ 'id': '1', 'type': 'function', 'function': { 'name': 'hans__run_shell', 'arguments': '{oops' } }], None)
  chat, sent = run_chat(monkeypatch, [bad, answer_turn('sorry')], ['go'])
  tool_message = sent[1][-1]
  assert tool_message['role'] == 'tool' and 'Invalid JSON' in tool_message['content']
  assert [m['role'] for m in chat.conversation] == ['system', 'user', 'assistant']


def test_each_model_request_is_recorded_in_usage(monkeypatch):
  usage = { 'prompt': 10, 'completion': 2, 'total': 12, 'cached': 0, 'reasoning': 0 }
  chat, _ = run_chat(monkeypatch, [answer_turn('hello', usage)], ['hi'])
  assert chat.usage_by_model['test/model']['total'] == 12
  chat.clear()
  assert chat.usage_by_model == {}
