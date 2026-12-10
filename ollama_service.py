"""Start/check only the project's local Ollama service; no Codex settings."""
import argparse
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request

MODELS = ('qwen3.5:4b', 'qwen3.5:9b', 'embeddinggemma:300m')
URL = 'http://127.0.0.1:11434/api/tags'
_LOCK = threading.Lock()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _model_records():
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(URL, timeout=2) as response:
            raw = response.read(1_000_001)
        if len(raw) > 1_000_000:
            raise ValueError('The local Ollama model list was too large.')
        body = json.loads(raw)
        if not isinstance(body, dict) or not isinstance(body.get('models'), list):
            raise ValueError('The local Ollama model list was invalid.')
        for model in body['models']:
            if not isinstance(model, dict) or not isinstance(model.get('name'), str):
                raise ValueError('The local Ollama model list was invalid.')
        return body['models']
    except urllib.error.HTTPError:
        raise ValueError('The local Ollama service rejected the readiness check.') from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError('The local Ollama service returned an invalid readiness response.') from None


def _models():
    return [model['name'] for model in _model_records()]


def model_digest(model):
    """Read an installed local model identity without changing any settings."""
    if model not in MODELS: raise ValueError('Choose a supported local model.')
    try:
        matches=[item for item in _model_records() if item['name']==model]
        digest=matches[0].get('digest') if len(matches)==1 else None
        if not isinstance(digest,str) or not re.fullmatch(r'[0-9a-f]{64}',digest):
            raise ValueError('The installed local model identity is unavailable. Check Ollama and retry.')
        return digest
    except (urllib.error.URLError,OSError,TimeoutError):
        raise ValueError('Could not read the local model identity. Start Ollama and retry.') from None


def _executable():
    local = os.environ.get('LOCALAPPDATA')
    if local:
        installed = Path(local) / 'Programs' / 'Ollama' / 'ollama.exe'
        if installed.is_file():
            return str(installed)
    binary = shutil.which('ollama')
    if binary:
        return binary
    raise ValueError('Ollama is not installed. Install it locally, then try again.')


def ensure_ready(model, *, start=True, timeout=45):
    """Wait for the fixed local service and require an installed model.

    A new server gets an explicit loopback host in its own child environment.
    No global variables, credentials, model providers or config files are changed.
    Models are never downloaded automatically and no cloud fallback is used.
    """
    if model not in MODELS or type(start) is not bool or type(timeout) not in (int, float) or not 1 <= timeout <= 60:
        raise ValueError('Choose a supported local model and a readiness timeout from 1 to 60 seconds.')
    with _LOCK:
        process = None
        try:
            names = _models()
        except (urllib.error.URLError, OSError, TimeoutError):
            if not start:
                raise ValueError('Ollama is not running. Start the local service first.') from None
            child_env = os.environ.copy()
            child_env['OLLAMA_HOST'] = '127.0.0.1:11434'
            try:
                process = subprocess.Popen([_executable(), 'serve'], stdin=subprocess.DEVNULL,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                                           env=child_env)
            except OSError:
                raise ValueError('Ollama could not be started. Open Ollama and try again.') from None
            deadline = time.monotonic() + timeout
            while True:
                try:
                    names = _models()
                    break
                except (urllib.error.URLError, OSError, TimeoutError):
                    if time.monotonic() >= deadline:
                        raise ValueError('Ollama did not become ready in time. Open it and try again.') from None
                    time.sleep(0.2)
        if model not in names:
            raise ValueError('Ollama is running, but '+model+' is missing. Install it with: ollama pull '+model)
        return {'ready': True, 'model': model, 'started': process is not None}


def main():
    parser = argparse.ArgumentParser(description='Start/check local Ollama without changing Codex configuration.')
    parser.add_argument('--model', choices=MODELS, default=MODELS[0])
    args = parser.parse_args()
    try:
        result = ensure_ready(args.model)
        print('Local Ollama ready: ' + result['model'])
    except ValueError as exc:
        parser.exit(1, str(exc)+'\n')


if __name__ == '__main__':
    main()
