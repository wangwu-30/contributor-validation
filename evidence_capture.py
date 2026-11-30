"""Observe the unchanged native HTTP test and normal CLI service lifecycle."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import sys
import time

_installed = False


def install():
    global _installed
    if _installed:
        return
    _installed = True
    import requests
    import psutil
    import tests.utils as utils
    from transformers import AutoTokenizer
    from run_checks import E, QWEN_REV, SRC
    role = os.environ['CHECK_ROLE']
    assert role in ('candidate-http', 'normal-control')
    def save(suffix, data):
        (E / (role + suffix)).write_text(json.dumps(data, indent=2) + '\n')
    request = requests.sessions.Session.request
    def observed_request(self, method, url, *args, **kwargs):
        response = request(self, method, url, *args, **kwargs)
        if str(url).rstrip('/').endswith('/tokenize'):
            body = kwargs['json']
            assert body == {'model': 'Qwen/Qwen3-0.6B', 'prompt': 'The capital of France is'}
            expected = AutoTokenizer.from_pretrained(body['model'], revision=QWEN_REV).encode(body['prompt'])
            save('-response.json', dict(status=response.status_code, body=response.text,
                expected_ids=expected, request=body, model_revision=QWEN_REV, url=str(url)))
        return response
    requests.sessions.Session.request = observed_request
    start = utils.RemoteOpenAIServer._start_server
    shutdown = utils.RemoteOpenAIServer._shutdown
    def observed_start(self, model, args, env):
        assert model == 'Qwen/Qwen3-0.6B'
        self._capture_handle = (E / (role + '-service.log')).open('x')
        self._capture_start = time.time()
        if '--config' in args:
            import yaml
            config = Path(args[args.index('--config') + 1])
            (E / (role + '-config.yml')).write_bytes(config.read_bytes())
            self._capture_config = dict(path=str(config),sha256=hashlib.sha256(config.read_bytes()).hexdigest(),value=yaml.safe_load(config.read_text()))
        with contextlib.redirect_stdout(self._capture_handle), contextlib.redirect_stderr(self._capture_handle):
            start(self, model, args, env)
        import vllm
        assert Path(vllm.__file__).resolve() == SRC / 'vllm/__init__.py'
        self._capture_command = list(self.proc.args)
    def observed_shutdown(self):
        try:
            return shutdown(self)
        finally:
            if hasattr(self, '_capture_handle'):
                proc = self.proc
                survivors = []
                for p in psutil.process_iter(['pid', 'status']):
                    try:
                        if os.getpgid(p.pid) == proc.pid and p.status() != psutil.STATUS_ZOMBIE:
                            survivors.append(p.pid)
                    except (ProcessLookupError, PermissionError, psutil.NoSuchProcess):
                        pass
                self._capture_handle.close()
                save('-service.json', dict(command=self._capture_command,
                    exit_code=proc.poll(), stopped=proc.poll() is not None and not survivors,
                    remaining_processes=survivors, source=str(SRC), model_revision=QWEN_REV,
                    config=getattr(self, '_capture_config', None),
                    started_at=self._capture_start, ended_at=time.time()))
    utils.RemoteOpenAIServer._start_server = observed_start
    utils.RemoteOpenAIServer._shutdown = observed_shutdown


def pytest_configure(config):
    install()
