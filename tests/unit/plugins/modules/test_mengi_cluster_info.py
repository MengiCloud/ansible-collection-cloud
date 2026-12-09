# -*- coding: utf-8 -*-
# Copyright: Mengi Cloud
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import pytest

from ansible_collections.mengi.cloud.plugins.modules import mengi_cluster_info
from ansible_collections.mengi.cloud.tests.unit.plugins.modules.utils import (
    FakeApi,
    ModuleFail,
    api_error,
    run_module,
)

PRD = {'id': 'c1', 'name': 'acme-prd', 'organization_id': 'org-1'}
PRD_OTHER_ORG = {'id': 'c2', 'name': 'acme-prd', 'organization_id': 'org-2'}
TST = {'id': 'c3', 'name': 'acme-tst', 'organization_id': 'org-1'}


def api():
    fake = FakeApi()
    fake.on('GET', '/clusters', {'clusters': [PRD, PRD_OTHER_ORG, TST], 'total': 3})
    fake.on('GET', '/clusters/c3', TST)
    fake.on('GET', '/clusters/gone', api_error('GET', '/clusters/gone', 404, 'not found'))
    fake.on('GET', '/clusters/broken', api_error('GET', '/clusters/broken', 500, 'database unavailable'))
    return fake


@pytest.mark.parametrize('filters, ids', [
    (dict(), ['c1', 'c2', 'c3']),
    (dict(name='acme-prd'), ['c1', 'c2']),
    (dict(organization_id='org-1'), ['c1', 'c3']),
    (dict(name='acme-prd', organization_id='org-2'), ['c2']),
    (dict(name='missing'), []),
    (dict(cluster_id='c3'), ['c3']),
    (dict(cluster_id='c3', name='acme-prd'), []),
    (dict(cluster_id='gone'), []),
])
def test_clusters_match_every_filter_given(filters, ids):
    result = run_module(mengi_cluster_info.main, api(), filters)
    assert result['changed'] is False
    assert [c['id'] for c in result['clusters']] == ids


def test_cluster_id_is_looked_up_directly():
    fake = api()
    run_module(mengi_cluster_info.main, fake, dict(cluster_id='c3'))
    assert [c[:2] for c in fake.calls] == [('GET', '/clusters/c3')]


def test_cluster_id_stays_one_path_segment():
    fake = api()
    fake.on('GET', '/clusters/c3%2F..%2Fsecrets', api_error('GET', '/clusters/c3%2F..%2Fsecrets', 404, 'not found'))
    result = run_module(mengi_cluster_info.main, fake, dict(cluster_id='c3/../secrets'))
    assert result['clusters'] == []


def test_check_mode_reads_as_usual():
    result = run_module(mengi_cluster_info.main, api(), dict(name='acme-tst'), check_mode=True)
    assert [c['id'] for c in result['clusters']] == ['c3']


def test_api_error_other_than_not_found_fails():
    with pytest.raises(ModuleFail) as failure:
        run_module(mengi_cluster_info.main, api(), dict(cluster_id='broken'))
    assert 'database unavailable' in failure.value.args[0]['msg']


CLUSTERS = [
    {'id': '1', 'name': 'acme-prd', 'organization_id': '5d1f3c2a-fbad'},
    {'id': '2', 'name': 'acme-prd', 'organization_id': '6e2a4d3b-fbad'},
    {'id': '3', 'name': 'other', 'organization_id': '5d1f3c2a-fbad'},
]


def test_finds_the_cluster_the_way_mengi_cluster_does():
    fake = FakeApi()
    fake.on('GET', '/clusters', {'clusters': CLUSTERS, 'total': len(CLUSTERS)})
    result = run_module(mengi_cluster_info.main, fake, dict(name='Acme-PRD', organization_id='5D1F3C2A-FBAD'))
    assert [c['id'] for c in result['clusters']] == ['1']
