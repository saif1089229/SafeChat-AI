import os
import subprocess
import sys

import pytest
from conftest import APP_DIR


def start(key):
    env = {**os.environ, 'MESSAGE_ENCRYPTION_KEY': key}
    return subprocess.run([sys.executable, '-c', 'import main'], cwd=APP_DIR, env=env, capture_output=True, text=True)


@pytest.mark.parametrize('key', ['', '   '])
def test_server_refuses_to_start_without_a_key(key):
    result = start(key)
    assert result.returncode != 0
    assert 'MESSAGE_ENCRYPTION_KEY is not set' in result.stderr


@pytest.mark.parametrize('key', ['a-text-password', 'c2hvcnQ='])
def test_server_refuses_an_invalid_key(key):
    result = start(key)
    assert result.returncode != 0
    assert '32 random bytes' in result.stderr
    assert key not in result.stderr


def test_server_starts_with_a_key():
    assert start(os.environ['MESSAGE_ENCRYPTION_KEY']).returncode == 0
