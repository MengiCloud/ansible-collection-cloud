# -*- coding: utf-8 -*-
# Copyright: Mengi Cloud
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import pytest

from ansible_collections.mengi.cloud.plugins.modules import mengi_database
from ansible_collections.mengi.cloud.tests.unit.plugins.modules.utils import (
    FakeApi,
    ModuleFail,
    api_error,
    run_module,
    sequence,
)

CLUSTER = {'id': 'cluster-1', 'name': 'acme-prd', 'organization_id': 'org-1'}
DB_ID = 'd0d0d0d0-1111-2222-3333-444444444444'


def args(**overrides):
    """The module's arguments; an override of None leaves that option out."""
    spec = dict(name='netbox-db', cluster_name='acme-prd', engine='postgresql', engine_version='17',
                database_name='netbox', storage_size_gb=10)
    spec.update(overrides)
    return dict((k, v) for k, v in spec.items() if v is not None)


def live_db(**overrides):
    db = dict(id=DB_ID, name='netbox-db', cluster_id='cluster-1', engine='postgresql', engine_version='17',
              database_name='netbox', storage_size_gb=10, status='running',
              connection_host='netbox-db-rw.db.svc', connection_port=5432)
    db.update(overrides)
    return db


def api(databases):
    fake = FakeApi()
    fake.on('GET', '/clusters', {'clusters': [CLUSTER], 'total': 1})
    fake.on('GET', '/databases', {'databases': databases, 'total': len(databases)})
    fake.on('GET', '/databases/' + DB_ID, live_db())
    fake.on('GET', '/secrets', {'secrets': [
        {'name': 'DB_OTHER_DB_PASSWORD', 'key': 'db_ffffffff_DB_OTHER_DB_PASSWORD', 'database_id': 'ffffffff'},
        {'name': 'NETBOX_DB_USER', 'key': 'db_d0d0d0d0_USER', 'database_id': 'd0d0d0d0'},
        {'name': 'DB_NETBOX_DB_PASSWORD', 'key': 'db_d0d0d0d0_DB_NETBOX_DB_PASSWORD', 'database_id': 'd0d0d0d0'},
    ], 'total': 3})
    return fake


def test_existing_database_returns_its_connection_and_password_key():
    fake = api([live_db()])
    result = run_module(mengi_database.main, fake, args())
    assert result['changed'] is False
    assert (result['host'], result['port']) == ('netbox-db-rw.db.svc', '5432')
    assert result['password_secret_key'] == 'db_d0d0d0d0_DB_NETBOX_DB_PASSWORD'
    assert fake.writes() == []
    assert result['id'] == DB_ID and result['database']['name'] == 'netbox-db'
    assert [q['cluster_id'] for m, p, q in fake.queries if p == '/databases'] == ['cluster-1']
    # The password secret lives in the cluster's organization.
    assert ('GET', '/secrets', {'organization_id': 'org-1'}) in fake.queries


def test_drift_is_reported_not_changed():
    fake = api([live_db(storage_size_gb=20)])
    result = run_module(mengi_database.main, fake, args())
    assert result['changed'] is False
    assert result['drift'] == ['storage_size_gb: wanted 10, live 20']
    assert any('storage_size_gb' in w for w in result.get('warnings', []))
    assert fake.writes() == []


def test_numbers_returned_as_text_are_not_drift():
    fake = api([live_db(storage_size_gb='10', engine_version=17)])
    assert run_module(mengi_database.main, fake, args())['drift'] == []


def test_missing_database_is_created_and_waited_for():
    fake = api([])
    fake.on('POST', '/databases', live_db(status='provisioning', connection_host=None))
    fake.on('GET', '/databases/' + DB_ID, sequence(live_db(status='running', connection_host=None), live_db()))
    result = run_module(mengi_database.main, fake, args())
    assert result['changed'] is True
    [(method, path, body)] = fake.writes()
    assert (method, path) == ('POST', '/databases')
    assert body == {'name': 'netbox-db', 'cluster_id': 'cluster-1', 'engine': 'postgresql', 'engine_version': '17',
                    'database_name': 'netbox', 'storage_size_gb': 10}
    assert result['diff'] == {'before': {}, 'after': body}
    assert result['host'] == 'netbox-db-rw.db.svc'
    assert result['drift'] == []


def test_check_mode_does_not_create():
    fake = api([])
    result = run_module(mengi_database.main, fake, args(), check_mode=True)
    assert result['changed'] is True and fake.writes() == []
    assert result['password_secret_key'] == ''
    assert result['database'] == {'name': 'netbox-db'}
    assert (result['id'], result['host'], result['port'], result['drift']) == ('', '', '', [])
    assert result['diff']['after']['engine'] == 'postgresql'


def test_failed_database_fails():
    fake = api([live_db(status='provisioning', connection_host=None)])
    fake.on('GET', '/databases/' + DB_ID, live_db(status='error', error_message='no capacity'))
    with pytest.raises(ModuleFail) as failure:
        run_module(mengi_database.main, fake, args())
    assert 'no capacity' in failure.value.args[0]['msg']


def test_creating_needs_engine_and_version():
    fake = api([])
    with pytest.raises(ModuleFail) as failure:
        run_module(mengi_database.main, fake, args(engine_version=None))
    assert 'engine_version' in failure.value.args[0]['msg']
    assert fake.writes() == []


def test_another_database_on_the_cluster_does_not_count():
    fake = api([live_db(id='e0e0e0e0-0000', name='other-db')])
    fake.on('POST', '/databases', live_db())
    run_module(mengi_database.main, fake, args())
    assert [w[:2] for w in fake.writes()] == [('POST', '/databases')]


def test_without_wait_a_database_not_ready_yet_has_no_connection():
    pending = live_db(status='provisioning', connection_host=None, connection_port=None)
    fake = api([pending])
    # A module that waited would poll on into the failure.
    fake.on('GET', '/databases/' + DB_ID, sequence(pending, live_db(status='failed')))
    result = run_module(mengi_database.main, fake, args(wait=False))
    assert result['database']['status'] == 'provisioning'
    assert (result['host'], result['port'], result['password_secret_key']) == ('', '', '')


def test_ready_database_without_a_password_secret_fails():
    fake = api([live_db()])
    fake.on('GET', '/secrets', {'secrets': [], 'total': 0})
    with pytest.raises(ModuleFail) as failure:
        run_module(mengi_database.main, fake, args())
    assert 'netbox-db' in failure.value.args[0]['msg']


def test_cluster_given_by_id():
    fake = api([live_db()])
    fake.on('GET', '/clusters/cluster-1', CLUSTER)
    result = run_module(mengi_database.main, fake, args(cluster_name=None, cluster_id='cluster-1'))
    assert result['id'] == DB_ID
    assert ('GET', '/clusters/cluster-1', None) in fake.calls


def test_missing_cluster_fails_naming_it():
    fake = api([])
    with pytest.raises(ModuleFail) as failure:
        run_module(mengi_database.main, fake, args(cluster_name='acme-tst'))
    assert 'acme-tst' in failure.value.args[0]['msg']
    assert fake.writes() == []


@pytest.mark.parametrize('clusters', [dict(cluster_id='cluster-1'), dict(cluster_name=None)])
def test_cluster_is_given_exactly_once(clusters):
    fake = api([live_db()])
    with pytest.raises(ModuleFail):
        run_module(mengi_database.main, fake, args(**clusters))
    assert fake.calls == []


def test_api_refusal_is_the_failure_message():
    fake = api([])
    fake.on('POST', '/databases', api_error('POST', '/databases', 422, 'engine_version 9 is not offered'))
    with pytest.raises(ModuleFail) as failure:
        run_module(mengi_database.main, fake, args())
    assert 'engine_version 9 is not offered' in failure.value.args[0]['msg']
