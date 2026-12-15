# -*- coding: utf-8 -*-
# Copyright: Mengi Cloud
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import json

import pytest

from ansible_collections.mengi.cloud.plugins.modules import mengi_deployment
from ansible_collections.mengi.cloud.tests.unit.plugins.modules.utils import (
    FakeApi,
    ModuleFail,
    api_error,
    run_module,
    sequence,
)

CLUSTER = {'id': 'cluster-1', 'name': 'acme-prd', 'organization_id': 'org-1'}
DEP_ID = 'abcd1234-0000-0000-0000-000000000000'
HOST = 'abcd1234.apps.mengi.cloud'
VALUES = 'ingress:\n  host: ${self.host}\n'


def args(**overrides):
    """The module's arguments; an override of None leaves that option out."""
    spec = dict(
        name='odoo', cluster_name='acme-prd', deployment_type='docker', docker_image='odoo:19.0',
        container_port=8069, cpu_request=0.5, memory_request_mb=1024,
        image_update_strategy='digest', image_update_constraint='19.0',
        environment_variables=[
            dict(name='PGHOST', value='odoo-db-rw'),
            dict(name='PGPASSWORD', secret_ref='db_11111111_PASSWORD'),
        ],
    )
    spec.update(overrides)
    return dict((k, v) for k, v in spec.items() if v is not None)


def live(**overrides):
    deployment = dict(
        id=DEP_ID, name='odoo', cluster_id='cluster-1', deployment_type='docker', app_type='web_app',
        container_port=8069, cpu_request=0.5, memory_request_mb=1024, status='running',
        image_update_strategy='digest', image_update_constraint='19.0', endpoint_url=None,
        config=dict(environment_variables=[
            dict(name='PGPASSWORD', secret_ref='db_11111111_PASSWORD'),
            dict(name='PGHOST', value='odoo-db-rw'),
        ]),
    )
    deployment.update(overrides)
    return deployment


def api(deployments):
    fake = FakeApi()
    fake.on('GET', '/clusters', {'clusters': [CLUSTER], 'total': 1})
    fake.on('GET', '/deployments', {'deployments': deployments, 'total': len(deployments)})
    fake.on('GET', '/deployments/' + DEP_ID, live())
    fake.on('PATCH', '/deployments/' + DEP_ID, {})
    fake.on('POST', '/deployments', live(status='pending'))
    return fake


def test_in_sync_with_reordered_environment():
    fake = api([live()])
    result = run_module(mengi_deployment.main, fake, args())
    assert result['changed'] is False
    assert fake.writes() == []
    assert result['host'] == HOST
    assert result['changes'] == []
    assert result['deployment']['name'] == 'odoo'
    assert [q['cluster_id'] for m, p, q in fake.queries if p == '/deployments'] == ['cluster-1']


def test_only_differing_fields_are_patched():
    fake = api([live(memory_request_mb=512)])
    result = run_module(mengi_deployment.main, fake, args())
    assert fake.writes() == [('PATCH', '/deployments/' + DEP_ID, {'memory_request_mb': 1024})]
    assert result['changes'] == ['memory_request_mb']
    # No text diffs for values that were not given.
    assert result['diff'] == [{'before': {'memory_request_mb': 512}, 'after': {'memory_request_mb': 1024}}]


def test_environment_change_replaces_the_list_and_hides_values_in_the_diff():
    fake = api([live()])
    env = [dict(name='PGHOST', value='new-host'), dict(name='PGPASSWORD', secret_ref='db_11111111_PASSWORD')]
    result = run_module(mengi_deployment.main, fake, args(environment_variables=env))
    [(method, path, body)] = fake.writes()
    assert body == {'environment_variables': env}
    assert 'new-host' not in json.dumps(result['diff'])
    after = result['diff'][0]['after']['environment_variables']
    assert after['PGPASSWORD'] == 'secret:db_11111111_PASSWORD'
    assert after['PGHOST'].startswith('value:')
    assert after['PGHOST'] != result['diff'][0]['before']['environment_variables']['PGHOST']


def test_check_mode_reports_without_patching():
    fake = api([live(cpu_request=1.0)])
    result = run_module(mengi_deployment.main, fake, args(), check_mode=True)
    assert result['changed'] is True and fake.writes() == []


@pytest.mark.parametrize('overrides', [
    dict(deployment_type='helm'),
    dict(container_port=8080),
    dict(app_type='api'),
])
def test_immutable_drift_fails(overrides):
    fake = api([live()])
    with pytest.raises(ModuleFail) as failure:
        run_module(mengi_deployment.main, fake, args(**overrides))
    assert 'cannot change' in failure.value.args[0]['msg']
    [(field, wanted)] = overrides.items()
    [line] = [line for line in failure.value.args[0]['drift'] if line.startswith(field + ':')]
    # The line shows the value asked for and the live one.
    assert repr(wanted) in line and repr(live()[field]) in line
    assert fake.writes() == []


def test_image_is_not_reconciled():
    fake = api([live(docker_image='odoo:19.0@sha256:abc')])
    assert run_module(mengi_deployment.main, fake, args())['changed'] is False


def test_values_get_the_existing_deployments_own_host():
    fake = api([live(custom_values_yaml='ingress:\n  host: old\n')])
    run_module(mengi_deployment.main, fake, args(custom_values_yaml=VALUES))
    [(method, path, body)] = fake.writes()
    assert body == {'custom_values_yaml': 'ingress:\n  host: ' + HOST + '\n'}


def test_values_diff_is_a_text_diff():
    fake = api([live(custom_values_yaml='ingress:\n  host: old')])
    result = run_module(mengi_deployment.main, fake, args(custom_values_yaml=VALUES))
    text = result['diff'][1]
    assert text['before'] == 'ingress:\n  host: old\n'
    assert text['after'] == 'ingress:\n  host: ' + HOST + '\n'
    assert text['before_header'] == text['after_header'] == 'odoo custom_values_yaml'


def test_endpoint_url_is_the_host_when_set():
    fake = api([live(endpoint_url='https://erp.example.com/', custom_values_yaml='host: erp.example.com\n')])
    result = run_module(mengi_deployment.main, fake, args(custom_values_yaml='host: ${self.host}\n'))
    assert result['changed'] is False
    assert result['host'] == 'erp.example.com'


def test_create_sends_patch_only_fields_and_own_host_afterwards():
    fake = api([])
    result = run_module(mengi_deployment.main, fake, args(custom_values_yaml=VALUES))
    (post, patch) = fake.writes()
    assert post[:2] == ('POST', '/deployments')
    assert post[2]['cluster_id'] == 'cluster-1'
    assert post[2]['name'] == 'odoo'
    assert 'image_update_strategy' not in post[2]
    assert 'pending.invalid' in post[2]['custom_values_yaml']
    assert patch == ('PATCH', '/deployments/' + DEP_ID, {
        'image_update_strategy': 'digest',
        'image_update_constraint': '19.0',
        'custom_values_yaml': 'ingress:\n  host: ' + HOST + '\n',
    })
    assert result['changed'] is True and result['id'] == DEP_ID
    assert len(result['changes']) == 1
    settings, values = result['diff']
    assert settings['after']['docker_image'] == 'odoo:19.0'
    assert 'odoo-db-rw' not in json.dumps(settings)
    assert values['before'] == '' and values['after'].startswith('ingress:')


def test_check_mode_does_not_create():
    fake = api([])
    result = run_module(mengi_deployment.main, fake, args(), check_mode=True)
    assert result['changed'] is True and fake.writes() == [] and result['host'] == ''
    assert result['deployment'] == {'name': 'odoo'} and result['id'] == ''


def test_deployment_of_that_name_on_another_cluster_does_not_count():
    fake = api([live(cluster_id='cluster-2')])
    run_module(mengi_deployment.main, fake, args())
    assert fake.writes()[0][:2] == ('POST', '/deployments')


def test_value_and_secret_ref_together_are_refused():
    fake = api([live()])
    with pytest.raises(ModuleFail):
        run_module(mengi_deployment.main, fake, args(environment_variables=[dict(name='X', value='1', secret_ref='Y')]))


def test_own_host_in_an_environment_value_of_a_new_deployment_follows_in_a_patch():
    fake = api([])
    env = [dict(name='SITE_URL', value='https://${self.host}/')]
    run_module(mengi_deployment.main, fake, args(environment_variables=env))
    (post, patch) = fake.writes()
    assert post[2]['environment_variables'] == [{'name': 'SITE_URL', 'value': 'https://pending.invalid/'}]
    assert patch[2]['environment_variables'] == [{'name': 'SITE_URL', 'value': 'https://' + HOST + '/'}]


def test_own_host_in_an_environment_value_is_compared_filled_in():
    env = [dict(name='SITE_URL', value='https://${self.host}/')]
    fake = api([live(config=dict(environment_variables=[dict(name='SITE_URL', value='https://' + HOST + '/')]))])
    assert run_module(mengi_deployment.main, fake, args(environment_variables=env))['changed'] is False
    fake = api([live(config=dict(environment_variables=[dict(name='SITE_URL', value='https://old/')]))])
    run_module(mengi_deployment.main, fake, args(environment_variables=env))
    [(method, path, body)] = fake.writes()
    assert body == {'environment_variables': [{'name': 'SITE_URL', 'value': 'https://' + HOST + '/'}]}


def test_changed_secret_reference_is_patched():
    env = [dict(name='PGHOST', value='odoo-db-rw'), dict(name='PGPASSWORD', secret_ref='db_22222222_PASSWORD')]
    fake = api([live()])
    run_module(mengi_deployment.main, fake, args(environment_variables=env))
    [(method, path, body)] = fake.writes()
    assert body == {'environment_variables': env}


def test_args_diff_is_a_text_diff_one_line_each():
    fake = api([live(args=['--workers', '2'])])
    result = run_module(mengi_deployment.main, fake, args(args=['--workers', '4']))
    assert fake.writes() == [('PATCH', '/deployments/' + DEP_ID, {'args': ['--workers', '4']})]
    [text] = result['diff'][1:]
    assert text['before_header'] == 'odoo args'
    assert (text['before'], text['after']) == ('--workers\n2\n', '--workers\n4\n')


def test_wait_polls_until_running():
    fake = api([live(status='deploying')])
    fake.on('GET', '/deployments/' + DEP_ID, sequence(live(status='deploying'), live()))
    result = run_module(mengi_deployment.main, fake, args(wait=True))
    assert result['deployment']['status'] == 'running'


def test_wait_fails_on_failed_state():
    fake = api([live(status='deploying')])
    fake.on('GET', '/deployments/' + DEP_ID, live(status='failed', error_message='image pull failed'))
    with pytest.raises(ModuleFail) as failure:
        run_module(mengi_deployment.main, fake, args(wait=True))
    assert 'image pull failed' in failure.value.args[0]['msg']
    assert 'odoo' in failure.value.args[0]['msg']


def test_wait_gives_up_after_wait_timeout():
    fake = api([live(status='deploying')])
    fake.on('GET', '/deployments/' + DEP_ID, live(status='deploying'))
    with pytest.raises(ModuleFail) as failure:
        run_module(mengi_deployment.main, fake, args(wait=True, wait_timeout=60))
    assert 'timed out' in failure.value.args[0]['msg']


def test_changed_deployment_is_read_back():
    fake = api([live(memory_request_mb=512)])
    fake.on('GET', '/deployments/' + DEP_ID, live(status='updating'))
    result = run_module(mengi_deployment.main, fake, args())
    assert result['deployment']['status'] == 'updating'


def test_cluster_given_by_id():
    fake = api([live()])
    fake.on('GET', '/clusters/cluster-1', CLUSTER)
    result = run_module(mengi_deployment.main, fake, args(cluster_name=None, cluster_id='cluster-1'))
    assert result['id'] == DEP_ID
    assert ('GET', '/clusters/cluster-1', None) in fake.calls


def test_missing_cluster_fails_naming_it():
    fake = api([])
    with pytest.raises(ModuleFail) as failure:
        run_module(mengi_deployment.main, fake, args(cluster_name='acme-tst'))
    assert 'acme-tst' in failure.value.args[0]['msg']
    assert fake.writes() == []


@pytest.mark.parametrize('clusters', [dict(cluster_id='cluster-1'), dict(cluster_name=None)])
def test_cluster_is_given_exactly_once(clusters):
    fake = api([live()])
    with pytest.raises(ModuleFail):
        run_module(mengi_deployment.main, fake, args(**clusters))
    assert fake.calls == []


def test_api_refusal_is_the_failure_message():
    fake = api([live(memory_request_mb=512)])
    fake.on('PATCH', '/deployments/' + DEP_ID, api_error('PATCH', '/deployments/' + DEP_ID, 422, 'memory too low'))
    with pytest.raises(ModuleFail) as failure:
        run_module(mengi_deployment.main, fake, args())
    assert 'memory too low' in failure.value.args[0]['msg']


# What the API stored, read back from a local backend, for each setting as given.
@pytest.mark.parametrize('given, stored', [
    (dict(volumes=[{'path': '/data', 'sizeGb': 1}]), dict(volumes=[{'path': '/data', 'sizeGb': 10, 'purpose': None}])),
    (dict(volumes=[{'path': '/data'}]), dict(volumes=[{'path': '/data', 'sizeGb': 10, 'purpose': None}])),
    (dict(health_checks={'liveness': {'path': '/healthz'}}),
     dict(health_checks={'liveness': {'path': '/healthz', 'enabled': True}})),
    (dict(health_checks={'liveness': {'path': '/healthz', 'type': None}}),
     dict(health_checks={'liveness': {'path': '/healthz', 'enabled': True}})),
    (dict(command=[], args=[], additional_ports=[], health_checks={}, custom_domain=''), dict()),
    (dict(additional_ports=[{'port': 9000, 'name': None}]), dict(additional_ports=[{'port': 9000}])),
    (dict(custom_domain=' erp.example.com '), dict(custom_domain='erp.example.com')),
    (dict(custom_domain='erp.example.com', custom_domain_target=' 203.0.113.7 '),
     dict(custom_domain='erp.example.com', custom_domain_target='203.0.113.7')),
])
def test_settings_match_the_form_the_api_stores_them_in(given, stored):
    config = dict(live()['config'], **stored)
    fake = api([live(config=config)])
    result = run_module(mengi_deployment.main, fake, args(**given))
    assert result['changed'] is False
    assert fake.writes() == []


@pytest.mark.parametrize('given, stored, patch', [
    (dict(volumes=[{'path': '/data', 'sizeGb': 20}]), dict(volumes=[{'path': '/data', 'sizeGb': 10, 'purpose': None}]),
     {'volumes': [{'path': '/data', 'sizeGb': 20}]}),
    (dict(command=[]), dict(command=['run']), {'command': []}),
    (dict(health_checks={'liveness': {'path': '/healthz', 'enabled': False}}),
     dict(health_checks={'liveness': {'path': '/healthz', 'enabled': True}}),
     {'health_checks': {'liveness': {'path': '/healthz', 'enabled': False}}}),
])
def test_a_real_change_or_a_clear_is_still_patched(given, stored, patch):
    config = dict(live()['config'], **stored)
    fake = api([live(config=config)])
    run_module(mengi_deployment.main, fake, args(**given))
    assert fake.writes() == [('PATCH', '/deployments/' + DEP_ID, patch)]
