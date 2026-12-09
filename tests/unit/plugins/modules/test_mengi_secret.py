# -*- coding: utf-8 -*-
# Copyright: Mengi Cloud
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import base64
import json
import re

from unittest import mock

import pytest

from ansible_collections.mengi.cloud.plugins.modules import mengi_secret
from ansible_collections.mengi.cloud.tests.unit.plugins.modules.utils import (
    FakeApi,
    ModuleFail,
    api_error,
    http_error,
    http_response,
    printed_result,
    run_module,
    run_module_over_http,
)


def api(secrets):
    fake = FakeApi()
    fake.on('GET', '/secrets', {'secrets': secrets, 'total': len(secrets)})
    # Like the API: the name is stored upper-cased.
    fake.on('POST', '/secrets', lambda query, body: {'name': body['name'].upper(), 'key': body['name'].upper()})
    return fake


def test_a_name_in_lower_case_finds_the_secret_the_api_stored_upper_cased():
    fake = api([{'name': 'NETBOX_KEY', 'key': 'NETBOX_KEY'}])
    result = run_module(mengi_secret.main, fake, dict(name='netbox_key', format='token'))
    assert result['changed'] is False
    assert fake.writes() == []


def test_existing_organization_secret_is_never_changed():
    fake = api([{'name': 'APP_KEY', 'key': 'APP_KEY'}])
    result = run_module(mengi_secret.main, fake, dict(name='APP_KEY', organization_id='org-1', value='new'))
    assert result['changed'] is False
    assert fake.writes() == []
    assert (result['name'], result['key']) == ('APP_KEY', 'APP_KEY')
    assert fake.queries == [('GET', '/secrets', {'organization_id': 'org-1'})]


def test_a_deployment_scoped_secret_of_that_name_does_not_count():
    fake = api([{'name': 'APP_KEY', 'key': 'deploy_abc_APP_KEY', 'deployment_id': 'abcdef12'}])
    result = run_module(mengi_secret.main, fake, dict(name='APP_KEY', organization_id='org-1', format='token'))
    assert result['changed'] is True
    [(method, path, body)] = fake.writes()
    assert body['organization_id'] == 'org-1'


def test_a_secret_of_that_name_in_another_organization_does_not_count():
    fake = api([{'name': 'APP_KEY', 'key': 'APP_KEY', 'organization_id': 'org-2'}])
    result = run_module(mengi_secret.main, fake, dict(name='APP_KEY', organization_id='org-1', format='token'))
    assert result['changed'] is True


def test_generated_value_is_sent_but_never_returned():
    fake = api([])
    result = run_module(mengi_secret.main, fake, dict(name='APP_KEY', organization_id='org-1', format='laravel'))
    [(method, path, body)] = fake.writes()
    assert re.match(r'^base64:[A-Za-z0-9+/]{43}=$', body['value'])
    assert body['value'] not in json.dumps(result)
    assert (result['name'], result['key']) == ('APP_KEY', 'APP_KEY')


def test_given_value_is_sent_and_masked():
    fake = api([])
    result = run_module(mengi_secret.main, fake, dict(name='EMAIL', value='admin@example.com'))
    [(method, path, body)] = fake.writes()
    assert body == {'name': 'EMAIL', 'value': 'admin@example.com'}
    assert 'admin@example.com' not in json.dumps(result)


def test_check_mode_creates_nothing():
    fake = api([])
    result = run_module(mengi_secret.main, fake, dict(name='APP_KEY', format='token'), check_mode=True)
    assert result['changed'] is True and fake.writes() == []
    assert result['diff'] == {'before': {}, 'after': {'name': 'APP_KEY', 'value': '<token>'}}
    assert (result['name'], result['key']) == ('APP_KEY', '')


@pytest.mark.parametrize('fmt, pattern', [
    ('token', r'^[A-Za-z0-9_-]{64}$'),
    ('hex40', r'^[0-9a-f]{40}$'),
])
def test_generated_formats(fmt, pattern):
    assert re.match(pattern, mengi_secret.generate(fmt))


def test_laravel_key_is_32_bytes():
    value = mengi_secret.generate('laravel')
    assert len(base64.b64decode(value[len('base64:'):])) == 32


def test_peppers_is_a_json_object_with_one_pepper():
    peppers = json.loads(mengi_secret.generate('peppers'))
    assert list(peppers) == ['1'] and len(peppers['1']) == 50


def test_generated_values_differ():
    assert mengi_secret.generate('token') != mengi_secret.generate('token')


def test_without_organization_the_personal_workspace_is_listed():
    fake = api([])
    run_module(mengi_secret.main, fake, dict(name='APP_KEY', format='token'))
    assert fake.queries[0] == ('GET', '/secrets', None)
    [(method, path, body)] = fake.writes()
    assert 'organization_id' not in body


def test_a_database_password_of_that_name_does_not_count():
    fake = api([{'name': 'APP_KEY', 'key': 'db_abc_APP_KEY', 'database_id': 'abcdef12'}])
    result = run_module(mengi_secret.main, fake, dict(name='APP_KEY', organization_id='org-1', format='token'))
    assert result['changed'] is True


def test_existing_secret_is_found_after_others():
    fake = api([{'name': 'OTHER', 'key': 'OTHER'}, {'name': 'APP_KEY', 'key': 'APP_KEY', 'organization_id': 'org-1'}])
    result = run_module(mengi_secret.main, fake, dict(name='APP_KEY', organization_id='org-1', format='token'))
    assert result['changed'] is False and fake.writes() == []


def test_existing_secret_without_a_key_returns_an_empty_key():
    fake = api([{'name': 'APP_KEY'}])
    assert run_module(mengi_secret.main, fake, dict(name='APP_KEY', format='token'))['key'] == ''


@pytest.mark.parametrize('given', [dict(), dict(value='x', format='token')])
def test_exactly_one_of_value_and_format(given):
    fake = api([])
    with pytest.raises(ModuleFail):
        run_module(mengi_secret.main, fake, dict(name='APP_KEY', **given))
    assert fake.calls == []


def test_api_refusal_is_the_failure_message():
    fake = api([])
    fake.on('POST', '/secrets', api_error('POST', '/secrets', 403, 'not a member of org-1'))
    with pytest.raises(ModuleFail) as failure:
        run_module(mengi_secret.main, fake, dict(name='APP_KEY', organization_id='org-1', format='token'))
    assert 'not a member of org-1' in failure.value.args[0]['msg']


def test_refused_value_is_not_echoed_in_the_failure():
    echo = {'detail': [{'msg': 'value too long', 'input': 'admin@example.com'}]}
    open_url = mock.Mock(side_effect=[http_response({'secrets': [], 'total': 0}), http_error(422, echo)])
    with pytest.raises(ModuleFail) as failure:
        run_module_over_http(mengi_secret.main, open_url, dict(name='EMAIL', value='admin@example.com'))
    assert 'admin@example.com' not in json.dumps(failure.value.args[0])
    assert '422' in failure.value.args[0]['msg']


def test_given_value_never_reaches_the_output():
    fake = api([])
    printed = printed_result(mengi_secret.main, fake, dict(name='EMAIL', value='admin@example.com'))
    assert printed['changed'] is True
    assert 'admin@example.com' not in json.dumps(printed)
    assert 'test-api-key' not in json.dumps(printed)
