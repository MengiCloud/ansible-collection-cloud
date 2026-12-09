# -*- coding: utf-8 -*-
# Copyright: Mengi Cloud
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import pytest

from ansible_collections.mengi.cloud.plugins.modules import mengi_deployment_info
from ansible_collections.mengi.cloud.tests.unit.plugins.modules.utils import (
    FakeApi,
    ModuleFail,
    run_module,
)

CLUSTER = {'id': 'cluster-1', 'name': 'acme-prd', 'organization_id': 'org-1'}
ODOO = {'id': 'abcd1234-0000', 'name': 'odoo', 'cluster_id': 'cluster-1', 'endpoint_url': None}
NETBOX = {'id': 'ef567890-0000', 'name': 'netbox', 'cluster_id': 'cluster-1', 'endpoint_url': 'https://netbox.example.com/'}
ELSEWHERE = {'id': '12345678-0000', 'name': 'odoo', 'cluster_id': 'cluster-2', 'endpoint_url': None}


def api():
    fake = FakeApi()
    fake.on('GET', '/clusters', {'clusters': [CLUSTER], 'total': 1})
    fake.on('GET', '/clusters/cluster-1', CLUSTER)
    fake.on('GET', '/deployments', {'deployments': [ODOO, NETBOX, ELSEWHERE], 'total': 3})
    return fake


def test_deployments_of_the_cluster_with_their_host():
    fake = api()
    result = run_module(mengi_deployment_info.main, fake, dict(cluster_name='acme-prd'))
    assert result['changed'] is False
    assert [(d['name'], d['host']) for d in result['deployments']] == [
        ('odoo', 'abcd1234.apps.mengi.cloud'),
        ('netbox', 'netbox.example.com'),
    ]
    assert [q['cluster_id'] for m, p, q in fake.queries if p == '/deployments'] == ['cluster-1']


def test_only_the_named_deployment():
    result = run_module(mengi_deployment_info.main, api(), dict(cluster_id='cluster-1', name='odoo'))
    assert [d['id'] for d in result['deployments']] == ['abcd1234-0000']


def test_check_mode_reads_as_usual():
    result = run_module(mengi_deployment_info.main, api(), dict(cluster_id='cluster-1'), check_mode=True)
    assert len(result['deployments']) == 2


def test_missing_cluster_fails_naming_it():
    with pytest.raises(ModuleFail) as failure:
        run_module(mengi_deployment_info.main, api(), dict(cluster_name='acme-tst'))
    assert 'acme-tst' in failure.value.args[0]['msg']


@pytest.mark.parametrize('clusters', [dict(cluster_name='acme-prd', cluster_id='cluster-1'), dict()])
def test_cluster_is_given_exactly_once(clusters):
    fake = api()
    with pytest.raises(ModuleFail):
        run_module(mengi_deployment_info.main, fake, clusters)
    assert fake.calls == []
