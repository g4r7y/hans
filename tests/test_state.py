import os

from hans.core import state


def test_is_within_working_dir():
  assert state.is_within_working_dir('sub/file.txt')
  assert state.is_within_working_dir(state.working_dir)
  assert not state.is_within_working_dir('..')
  assert not state.is_within_working_dir('sub/../../elsewhere')
  assert not state.is_within_working_dir('/etc/passwd')
  assert not state.is_within_working_dir('~')


def test_symlink_out_of_working_dir_is_outside(tmp_path):
  outside = tmp_path / 'outside'
  outside.mkdir()
  os.symlink(outside, os.path.join(state.working_dir, 'link'))
  assert not state.is_within_working_dir('link/file')
