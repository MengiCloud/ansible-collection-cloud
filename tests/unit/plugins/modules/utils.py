# -*- coding: utf-8 -*-
# Copyright: Mengi Cloud
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Runs a module's main() against an in-memory stand-in for the API."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import contextlib
import copy
import io
import json
import sys

from unittest import mock

from ansible.module_utils import basic
from ansible.module_utils.common.text.converters import to_bytes
from urllib.error import HTTPError

from ansible_collections.mengi.cloud.plugins.module_utils import mengi

try:
    from ansible.module_utils.testing import patch_module_args
except ImportError:  # ansible-core before 2.19
    @contextlib.contextmanager
    def patch_module_args(args):
        with mock.patch.object(basic, '_ANSIBLE_ARGS', to_bytes(json.dumps({'ANSIBLE_MODULE_ARGS': args}))):
            yield


class ModuleExit(Exception):
    pass


class ModuleFail(Exception):
    pass


def _exit_json(module, **result):
    raise ModuleExit(result)


def _fail_json(module, **result):
    raise ModuleFail(result)


class FakeApi:
    """Answers requests from a table of (method, path) -> response; a
    response may be a callable taking (query, body). Records every call,
    and in queries every call's query."""

    def __init__(self):
        self.routes = {}
        self.calls = []
        self.queries = []

    def on(self, method, path, response):
        self.routes[(method, path)] = response
        return self

    def request(self, method, path, query=None, body=None, sensitive=False):
        self.calls.append((method, path, copy.deepcopy(body)))
        self.queries.append((method, path, copy.deepcopy(query)))
        if (method, path) not in self.routes:
            raise AssertionError('unexpected request {0} {1}'.format(method, path))
        response = self.routes[(method, path)]
        return copy.deepcopy(response(query, body) if callable(response) else response)

    def writes(self):
        return [call for call in self.calls if call[0] != 'GET']


def api_error(method, path, status, text):
    """A response the API refuses with this status and text."""
    def answer(query, body):
        raise mengi.MengiApiError(method, path, status, text)
    return answer


def http_response(payload):
    """What open_url returns for a JSON answer; payload None is an empty body."""
    response = mock.Mock()
    response.read.return_value = b'' if payload is None else json.dumps(payload).encode()
    return response


def http_error(status, payload):
    """The error open_url raises when the API answers with status."""
    return HTTPError('https://api.example', status, 'error', {}, io.BytesIO(json.dumps(payload).encode()))


class FakeClock:
    """Stands in for the time module: sleeping moves the clock on at once,
    so a wait that never ends runs into its timeout instead of hanging."""

    def __init__(self):
        self.now = 1000000.0

    def time(self):
        return self.now

    def sleep(self, seconds):
        if not (isinstance(seconds, (int, float)) and seconds > 0):
            raise AssertionError('polled without waiting: sleep({0!r})'.format(seconds))
        self.now += seconds


@contextlib.contextmanager
def _module_args(args, check_mode, api_key):
    args = dict(args, _ansible_check_mode=check_mode, _ansible_diff=True)
    if api_key is not None:
        args['api_key'] = api_key
    with patch_module_args(args), mock.patch.object(mengi, 'time', FakeClock()):
        yield


def _result(main):
    warnings = []
    with mock.patch.object(basic.AnsibleModule, 'warn', lambda module, warning: warnings.append(warning)), \
            mock.patch.object(basic.AnsibleModule, 'exit_json', _exit_json), \
            mock.patch.object(basic.AnsibleModule, 'fail_json', _fail_json):
        try:
            main()
        except ModuleExit as e:
            return dict(e.args[0], warnings=warnings)
    raise AssertionError('module neither exited nor failed')


def _fake_client(api):
    return mock.patch.object(mengi.MengiClient, 'request', lambda self, *a, **kw: api.request(*a, **kw))


def run_module(main, api, args, check_mode=False):
    """main()'s result as a dict; raises ModuleFail with the failure's dict."""
    with _module_args(args, check_mode, 'test-api-key'), _fake_client(api):
        return _result(main)


def run_module_over_http(main, open_url, args, api_key='test-api-key'):
    """Like run_module, but through the real client, with open_url (a mock)
    in place of Ansible's. api_key=None leaves that option out."""
    with _module_args(args, False, api_key), mock.patch.object(mengi, 'open_url', open_url):
        return _result(main)


def printed_result(main, api, args):
    """The result main() prints through the real exit_json, which masks the
    values of no_log options, as a dict. Keys starting with _ansible_ are left
    out: they are for the controller (ansible-core 2.22 hands it the no_log
    values in one, to mask them in what it shows)."""
    out = io.StringIO()
    with _module_args(args, False, 'test-api-key'), _fake_client(api), mock.patch.object(sys, 'stdout', out):
        try:
            main()
        except SystemExit:
            pass
    printed = json.loads(out.getvalue())
    return dict((k, v) for k, v in printed.items() if not k.startswith('_ansible_'))


def sequence(*responses):
    """A response that answers each call with the next of responses, then the last."""
    remaining = list(responses)

    def answer(query, body):
        return remaining.pop(0) if len(remaining) > 1 else remaining[0]
    return answer
