# -*- coding: utf-8 -*-
# Copyright: Mengi Cloud
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import json
import socket

from unittest import mock

import pytest

from urllib.error import URLError

from ansible_collections.mengi.cloud.plugins.module_utils import mengi
from ansible_collections.mengi.cloud.plugins.modules import mengi_cluster_info, mengi_database
from ansible_collections.mengi.cloud.tests.unit.plugins.modules.utils import (
    ModuleFail,
    http_error,
    http_response,
    run_module_over_http,
)


class FakeModule:
    def __init__(self, **params):
        self.params = dict(api_key='k-123', api_url='https://api.example/api/v1/', validate_certs=True, timeout=5)
        self.params.update(params)


def test_request_sends_bearer_key_json_and_query():
    with mock.patch.object(mengi, 'open_url', return_value=http_response({'ok': 1})) as open_url:
        result = mengi.MengiClient(FakeModule()).request('PATCH', '/clusters/x', query={'a': 'b c'}, body={'n': 1})
    assert result == {'ok': 1}
    url = open_url.call_args[0][0]
    kwargs = open_url.call_args[1]
    assert url == 'https://api.example/api/v1/clusters/x?a=b+c'
    assert kwargs['method'] == 'PATCH'
    assert kwargs['headers']['Authorization'] == 'Bearer k-123'
    assert kwargs['headers']['Content-Type'] == 'application/json'
    assert kwargs['headers']['Accept'] == 'application/json'
    assert json.loads(kwargs['data']) == {'n': 1}


@pytest.mark.parametrize('validate_certs', [True, False])
def test_request_uses_the_tls_and_timeout_settings(validate_certs):
    module = FakeModule(validate_certs=validate_certs, timeout=7)
    with mock.patch.object(mengi, 'open_url', return_value=http_response({})) as open_url:
        mengi.MengiClient(module).get('/clusters')
    assert open_url.call_args[1]['validate_certs'] is validate_certs
    assert open_url.call_args[1]['timeout'] == 7
    # A GET carries no body.
    assert open_url.call_args[1]['data'] is None


def test_empty_answer_is_none():
    with mock.patch.object(mengi, 'open_url', return_value=http_response(None)):
        assert mengi.MengiClient(FakeModule()).patch('/clusters/x', {'n': 1}) is None


def test_http_error_carries_status_and_answer():
    with mock.patch.object(mengi, 'open_url', side_effect=http_error(404, {'detail': 'not found'})):
        with pytest.raises(mengi.MengiApiError) as error:
            mengi.MengiClient(FakeModule()).get('/clusters/x')
    assert error.value.status == 404
    assert 'not found' in str(error.value)
    assert 'GET /clusters/x' in str(error.value)


def test_unreachable_api_names_the_reason():
    with mock.patch.object(mengi, 'open_url', side_effect=URLError('connection refused')):
        with pytest.raises(mengi.MengiApiError) as error:
            mengi.MengiClient(FakeModule()).get('/clusters')
    assert error.value.status is None
    assert 'connection refused' in str(error.value)
    assert 'GET /clusters' in str(error.value)


def test_sensitive_request_error_withholds_the_answer():
    echo = {'detail': [{'msg': 'too long', 'input': 's3cret-value'}]}
    with mock.patch.object(mengi, 'open_url', side_effect=http_error(422, echo)):
        with pytest.raises(mengi.MengiApiError) as error:
            mengi.MengiClient(FakeModule()).post('/secrets', {'value': 's3cret-value'}, sensitive=True)
    assert 's3cret-value' not in str(error.value)
    assert error.value.status == 422


def test_a_read_timeout_names_the_request_and_withholds_the_body():
    with mock.patch.object(mengi, 'open_url', side_effect=socket.timeout('timed out')):
        with pytest.raises(mengi.MengiApiError) as error:
            mengi.MengiClient(FakeModule()).post('/secrets', {'value': 's3cret-value'}, sensitive=True)
    assert 'POST /secrets' in str(error.value)
    assert 'timed out' in str(error.value)
    assert 's3cret-value' not in str(error.value)


def test_paginate_follows_skip_until_total():
    pages = [{'items': [1, 2], 'total': 3}, {'items': [3], 'total': 3}]
    client = mengi.MengiClient(FakeModule())
    with mock.patch.object(client, 'get', side_effect=pages) as get:
        assert client.paginate('/things', 'items', {'cluster_id': 'c1'}) == [1, 2, 3]
    queries = [c[0][1] for c in get.call_args_list]
    assert [q['skip'] for q in queries] == [0, 2]
    assert all(q['cluster_id'] == 'c1' for q in queries)
    # The API refuses a page size above 100.
    assert all(0 < q['limit'] <= 100 for q in queries)


def test_find_cluster_refuses_an_ambiguous_name():
    client = mengi.MengiClient(FakeModule())
    clusters = [{'id': '1', 'name': 'a', 'organization_id': 'o1'}, {'id': '2', 'name': 'a', 'organization_id': 'o2'}]
    with mock.patch.object(client, 'list_clusters', return_value=clusters):
        with pytest.raises(mengi.MengiApiError):
            client.find_cluster(name='a')
        assert client.find_cluster(name='a', organization_id='o2')['id'] == '2'
        assert client.find_cluster(name='b') is None


def test_find_cluster_matches_the_name_and_organization_as_the_api_stores_them():
    client = mengi.MengiClient(FakeModule())
    clusters = [{'id': '1', 'name': 'shop-prd', 'organization_id': '5d1f3c2a-fbad'}]
    with mock.patch.object(client, 'list_clusters', return_value=clusters):
        assert client.find_cluster(name=' Shop-PRD ', organization_id='5D1F3C2A-FBAD')['id'] == '1'


@pytest.mark.parametrize('deployment, host', [
    ({'id': 'abcd1234-5678', 'endpoint_url': None}, 'abcd1234.apps.mengi.cloud'),
    ({'id': 'abcd1234-5678', 'endpoint_url': 'https://shop.example.com/'}, 'shop.example.com'),
    ({'id': 'abcd1234-5678', 'endpoint_url': 'http://shop.example.com'}, 'shop.example.com'),
])
def test_deployment_host(deployment, host):
    assert mengi.deployment_host(deployment) == host


def test_api_key_falls_back_to_the_environment():
    spec = mengi.mengi_argument_spec()
    assert spec['api_key']['no_log'] is True
    assert spec['api_key']['fallback'][1] == ['MENGI_API_KEY']
    assert spec['api_url']['default'] == 'https://api.mengi.cloud/api/v1'


# --- the connection options, as a module gets them --------------------------

def test_key_and_url_come_from_the_environment(monkeypatch):
    monkeypatch.setenv('MENGI_API_KEY', 'env-key')
    monkeypatch.setenv('MENGI_API_URL', 'https://api.test.example/api/v1')
    open_url = mock.Mock(return_value=http_response({'clusters': []}))
    run_module_over_http(mengi_cluster_info.main, open_url, {}, api_key=None)
    assert open_url.call_args[0][0] == 'https://api.test.example/api/v1/clusters'
    assert open_url.call_args[1]['headers']['Authorization'] == 'Bearer env-key'


def test_defaults_are_the_public_api_with_tls_checked(monkeypatch):
    monkeypatch.delenv('MENGI_API_URL', raising=False)
    open_url = mock.Mock(return_value=http_response({'clusters': []}))
    run_module_over_http(mengi_cluster_info.main, open_url, {})
    assert open_url.call_args[0][0] == 'https://api.mengi.cloud/api/v1/clusters'
    assert open_url.call_args[1]['validate_certs'] is True


def test_missing_api_key_fails_before_any_request(monkeypatch):
    monkeypatch.delenv('MENGI_API_KEY', raising=False)
    open_url = mock.Mock()
    with pytest.raises(ModuleFail) as failure:
        run_module_over_http(mengi_cluster_info.main, open_url, {}, api_key=None)
    assert 'api_key' in failure.value.args[0]['msg']
    assert not open_url.called


def test_refused_create_names_the_reason():
    # Only a request holding a secret withholds the API's answer.
    open_url = mock.Mock(side_effect=[
        http_response({'clusters': [{'id': 'c1', 'name': 'prd', 'organization_id': 'o1'}]}),
        http_response({'databases': [], 'total': 0}),
        http_error(422, {'detail': 'storage_size_gb must be at least 5'}),
    ])
    with pytest.raises(ModuleFail) as failure:
        run_module_over_http(mengi_database.main, open_url, dict(
            name='db', cluster_name='prd', engine='postgresql', engine_version='17', storage_size_gb=1))
    assert 'storage_size_gb must be at least 5' in failure.value.args[0]['msg']
    assert open_url.call_args[1]['method'] == 'POST'
