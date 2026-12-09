# -*- coding: utf-8 -*-
# Copyright: Mengi Cloud
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import pytest

from ansible_collections.mengi.cloud.plugins.modules import mengi_cluster
from ansible_collections.mengi.cloud.tests.unit.plugins.modules.utils import (
    FakeApi,
    ModuleFail,
    api_error,
    run_module,
    sequence,
)

CLUSTER_ID = 'c1a2b3c4-0000-0000-0000-000000000001'
CREDENTIAL_ID = 'cred-0001'


def args(**overrides):
    spec = dict(
        name='acme-prd',
        organization_id='org-1',
        provider='proxmox',
        region='pve01',
        tier='dedicated',
        use_byoc=True,
        cloud_credential_name='Acme Proxmox VE pve01',
        proxmox=dict(pool='mengi', workers=dict(count=1, scaling=dict(min=1, max=6), hosts=[], cores=4)),
    )
    spec.update(overrides)
    return spec


def live_cluster(**overrides):
    cluster = dict(
        id=CLUSTER_ID, name='acme-prd', organization_id='org-1', provider='proxmox', region='pve01',
        tier='dedicated', is_byoc=True, cloud_credential_id=CREDENTIAL_ID, status='running',
        max_nodes=None, proxmox=dict(worker_pools=[dict(name='workers', hosts=[])]),
    )
    cluster.update(overrides)
    return cluster


def api(clusters, pool_scaling=None, pool_size=1, pool_hosts=None):
    fake = FakeApi()
    fake.on('GET', '/clusters', {'clusters': clusters, 'total': len(clusters)})
    fake.on('GET', '/cloud-credentials', {'credentials': [
        {'id': CREDENTIAL_ID, 'name': 'Acme Proxmox VE pve01'},
        {'id': 'cred-other', 'name': 'Other'},
    ]})
    fake.on('GET', '/clusters/' + CLUSTER_ID + '/worker-pools/workers', {
        'name': 'workers', 'scaling': pool_scaling or {'min': 1, 'max': 6}, 'size': pool_size,
        'hosts': pool_hosts or [], 'members': [{'slot': n} for n in range(pool_size)],
    })
    fake.on('GET', '/clusters/' + CLUSTER_ID, live_cluster())
    for endpoint in ('/autoscaling', '/worker-hosts', '/worker-pools/workers', '/server-type', '/component-bundle'):
        fake.on('PATCH', '/clusters/' + CLUSTER_ID + endpoint, {})
    return fake


def test_in_sync_cluster_changes_nothing():
    fake = api([live_cluster()])
    result = run_module(mengi_cluster.main, fake, args())
    assert result['changed'] is False
    assert fake.writes() == []
    assert result['id'] == CLUSTER_ID
    assert result['organization_id'] == 'org-1'
    assert result['changes'] == []


def test_missing_cluster_is_created_without_scaling_and_with_the_credential_id():
    fake = api([])
    fake.on('POST', '/clusters', live_cluster(status='provisioning'))
    result = run_module(mengi_cluster.main, fake, args())
    assert result['changed'] is True
    [(method, path, body)] = fake.writes()
    assert (method, path) == ('POST', '/clusters')
    assert body['cloud_credential_id'] == CREDENTIAL_ID
    assert 'cloud_credential_name' not in body
    assert 'scaling' not in body['proxmox']['workers']
    assert body['proxmox']['workers']['count'] == 1
    assert body['proxmox']['pool'] == 'mengi'
    assert result['diff'] == {'before': {}, 'after': body}
    assert len(result['changes']) == 1


def test_check_mode_does_not_create():
    fake = api([])
    result = run_module(mengi_cluster.main, fake, args(), check_mode=True)
    assert result['changed'] is True
    assert fake.writes() == []
    assert result['id'] == ''
    assert result['cluster'] == {'name': 'acme-prd'}
    assert result['organization_id'] == 'org-1'
    assert result['diff']['after']['name'] == 'acme-prd'


def test_scaling_drift_patches_the_first_pool():
    fake = api([live_cluster()], pool_scaling={'min': 1, 'max': 3})
    result = run_module(mengi_cluster.main, fake, args())
    assert result['changed'] is True
    assert fake.writes() == [('PATCH', '/clusters/' + CLUSTER_ID + '/worker-pools/workers',
                              {'scaling': {'min': 1, 'max': 6}})]
    assert result['diff'] == {'before': {'workers.scaling': {'min': 1, 'max': 3}},
                              'after': {'workers.scaling': {'min': 1, 'max': 6}}}


def test_scaling_drift_in_check_mode_reports_without_writing():
    fake = api([live_cluster()], pool_scaling={'min': 2, 'max': 6})
    result = run_module(mengi_cluster.main, fake, args(), check_mode=True)
    assert result['changed'] is True
    assert fake.writes() == []


def test_fixed_count_without_scaling_is_set_through_autoscaling():
    proxmox = dict(workers=dict(count=3, hosts=[]))
    # max_nodes on the cluster is stale; the pool's size is the count.
    fake = api([live_cluster(max_nodes=3)], pool_size=1)
    result = run_module(mengi_cluster.main, fake, args(proxmox=proxmox))
    assert fake.writes() == [('PATCH', '/clusters/' + CLUSTER_ID + '/autoscaling',
                              {'autoscaling_enabled': False, 'min_nodes': 3, 'max_nodes': 3})]
    assert result['diff'] == {'before': {'workers.count': 1}, 'after': {'workers.count': 3}}


def test_fixed_count_in_line_with_the_pool_changes_nothing():
    fake = api([live_cluster(max_nodes=None)], pool_size=3, pool_scaling={'min': 3, 'max': 3})
    run_module(mengi_cluster.main, fake, args(proxmox=dict(workers=dict(count=3, hosts=[]))))
    assert fake.writes() == []


def test_fixed_count_with_autoscaling_bounds_is_refused():
    fake = api([live_cluster()])
    with pytest.raises(ModuleFail) as failure:
        run_module(mengi_cluster.main, fake, args(proxmox=dict(workers=dict(count=3)), min_nodes=1, max_nodes=6))
    assert 'proxmox.workers.count' in failure.value.args[0]['msg']
    assert 'min_nodes' in failure.value.args[0]['msg']
    assert fake.writes() == []


def test_worker_hosts_are_read_from_the_pool():
    proxmox = dict(workers=dict(count=1, scaling=dict(min=1, max=6), hosts=['pve01', 'pve02']))
    fake = api([live_cluster()], pool_hosts=['pve01', 'pve02'])
    run_module(mengi_cluster.main, fake, args(proxmox=proxmox))
    assert fake.writes() == []


def test_worker_hosts_drift_moves_workers():
    proxmox = dict(workers=dict(count=1, scaling=dict(min=1, max=6), hosts=['pve02']))
    fake = api([live_cluster()])
    result = run_module(mengi_cluster.main, fake, args(proxmox=proxmox))
    assert fake.writes() == [('PATCH', '/clusters/' + CLUSTER_ID + '/worker-hosts', {'hosts': ['pve02']})]
    assert result['diff'] == {'before': {'workers.hosts': []}, 'after': {'workers.hosts': ['pve02']}}


def test_server_type_and_bundle_drift():
    # The API refuses a server type change on a Proxmox VE cluster: this one runs on Hetzner.
    hetzner = dict(provider='hetzner', region='fsn1', is_byoc=False, cloud_credential_id=None, proxmox=None,
                   server_type='cx23', component_bundle_version='stable')
    fake = api([live_cluster(**hetzner)])
    result = run_module(mengi_cluster.main, fake, dict(name='acme-prd', organization_id='org-1', provider='hetzner',
                                                       region='fsn1', server_type='cx33', component_bundle_version='latest'))
    assert fake.writes() == [
        ('PATCH', '/clusters/' + CLUSTER_ID + '/server-type', {'server_type': 'cx33'}),
        ('PATCH', '/clusters/' + CLUSTER_ID + '/component-bundle', {'version': 'latest'}),
    ]
    assert result['diff'] == {
        'before': {'server_type': 'cx23', 'component_bundle_version': 'stable'},
        'after': {'server_type': 'cx33', 'component_bundle_version': 'latest'},
    }
    # One line per change, naming the setting and both values.
    server_type, bundle = result['changes']
    assert all(word in server_type for word in ('server_type', 'cx23', 'cx33'))
    assert all(word in bundle for word in ('component_bundle_version', 'stable', 'latest'))


def test_region_and_worker_hosts_match_in_any_case():
    proxmox = dict(workers=dict(count=1, scaling=dict(min=1, max=6), hosts=['PVE01']))
    fake = api([live_cluster()], pool_hosts=['pve01'])
    result = run_module(mengi_cluster.main, fake, args(name='Acme-PRD', region='PVE01', proxmox=proxmox))
    assert result['changed'] is False
    assert fake.writes() == []


@pytest.mark.parametrize('overrides, field, wanted, live', [
    (dict(region='pve02'), 'region', 'pve02', 'pve01'),
    (dict(tier='production'), 'tier', 'production', 'dedicated'),
    (dict(use_byoc=False), 'use_byoc', False, True),
    (dict(cloud_credential_name='Other'), 'cloud_credential_id', 'cred-other', CREDENTIAL_ID),
    # Fields left out are not compared, but the ones after them still are.
    (dict(provider=None, region='pve02'), 'region', 'pve02', 'pve01'),
])
def test_immutable_drift_fails_without_writing(overrides, field, wanted, live):
    fake = api([live_cluster()])
    with pytest.raises(ModuleFail) as failure:
        run_module(mengi_cluster.main, fake, args(**overrides))
    assert 'cannot change' in failure.value.args[0]['msg']
    [line] = [line for line in failure.value.args[0]['drift'] if line.startswith(field + ':')]
    # The line shows the value asked for and the live one.
    assert repr(wanted) in line and repr(live) in line
    assert fake.writes() == []


def test_unknown_credential_name_fails():
    fake = api([live_cluster()])
    with pytest.raises(ModuleFail) as failure:
        run_module(mengi_cluster.main, fake, args(cloud_credential_name='Missing'))
    assert 'Missing' in failure.value.args[0]['msg']


def test_same_name_in_another_organization_is_not_this_cluster():
    fake = api([live_cluster(organization_id='org-2')])
    fake.on('POST', '/clusters', live_cluster(id='new-id'))
    fake.on('GET', '/clusters/new-id', live_cluster(id='new-id'))
    run_module(mengi_cluster.main, fake, args())
    assert [w[:2] for w in fake.writes()] == [('POST', '/clusters')]


def test_same_name_in_two_organizations_is_told_apart_by_organization():
    other = live_cluster(id='other-id', organization_id='org-2')
    fake = api([other, live_cluster()])
    result = run_module(mengi_cluster.main, fake, args())
    assert result['id'] == CLUSTER_ID


def test_wait_polls_until_running():
    fake = api([live_cluster(status='provisioning')])
    fake.on('GET', '/clusters/' + CLUSTER_ID, sequence(live_cluster(status='provisioning'), live_cluster()))
    result = run_module(mengi_cluster.main, fake, args(wait=True))
    assert result['cluster']['status'] == 'running'


def test_wait_fails_on_error_state():
    fake = api([live_cluster(status='provisioning')])
    fake.on('GET', '/clusters/' + CLUSTER_ID, live_cluster(status='error', status_message='quota exceeded'))
    with pytest.raises(ModuleFail) as failure:
        run_module(mengi_cluster.main, fake, args(wait=True))
    assert 'quota exceeded' in failure.value.args[0]['msg']


def test_cluster_without_a_credential_is_created_without_looking_one_up():
    fake = api([])
    fake.on('POST', '/clusters', live_cluster(provider='hetzner', region='fsn1', is_byoc=False))
    hetzner = args(provider='hetzner', region='fsn1', use_byoc=None, cloud_credential_name=None, proxmox=None)
    run_module(mengi_cluster.main, fake, hetzner)
    assert [c for c in fake.calls if c[1] == '/cloud-credentials'] == []
    [(method, path, body)] = fake.writes()
    assert body == {'name': 'acme-prd', 'organization_id': 'org-1', 'provider': 'hetzner', 'region': 'fsn1',
                    'tier': 'dedicated'}


def test_credential_name_and_id_together_are_refused():
    fake = api([live_cluster()])
    with pytest.raises(ModuleFail):
        run_module(mengi_cluster.main, fake, args(cloud_credential_id=CREDENTIAL_ID))
    assert fake.writes() == []


def test_autoscaling_drift_patches_the_bounds():
    fake = api([live_cluster(autoscaling_enabled=False, min_nodes=None, max_nodes=None)])
    result = run_module(mengi_cluster.main, fake, args(proxmox=None, autoscaling_enabled=True, min_nodes=2, max_nodes=5))
    wanted = {'autoscaling_enabled': True, 'min_nodes': 2, 'max_nodes': 5}
    assert fake.writes() == [('PATCH', '/clusters/' + CLUSTER_ID + '/autoscaling', wanted)]
    assert result['diff'] == {
        'before': {'autoscaling': {'autoscaling_enabled': False, 'min_nodes': None, 'max_nodes': None}},
        'after': {'autoscaling': wanted},
    }


def test_autoscaling_bounds_left_out_keep_their_live_value():
    fake = api([live_cluster(autoscaling_enabled=True, min_nodes=2, max_nodes=5)])
    run_module(mengi_cluster.main, fake, args(proxmox=None, max_nodes=8))
    assert fake.writes() == [('PATCH', '/clusters/' + CLUSTER_ID + '/autoscaling',
                              {'autoscaling_enabled': True, 'min_nodes': 2, 'max_nodes': 8})]


def test_autoscaling_in_line_changes_nothing():
    fake = api([live_cluster(autoscaling_enabled=True, min_nodes=2, max_nodes=5)])
    result = run_module(mengi_cluster.main, fake, args(autoscaling_enabled=True, min_nodes=2, max_nodes=5))
    assert result['changed'] is False
    assert fake.writes() == []


@pytest.mark.parametrize('overrides', [dict(), dict(server_type='cx23', component_bundle_version='latest')])
def test_server_type_and_bundle_left_out_or_in_line_change_nothing(overrides):
    fake = api([live_cluster(server_type='cx23', component_bundle_version='latest')])
    run_module(mengi_cluster.main, fake, args(**overrides))
    assert fake.writes() == []


def test_without_wait_a_new_cluster_is_returned_as_it_is():
    fake = api([])
    fake.on('POST', '/clusters', live_cluster(status='provisioning'))
    # A module that waited would poll on into the error.
    fake.on('GET', '/clusters/' + CLUSTER_ID, sequence(live_cluster(status='provisioning'), live_cluster(status='error')))
    result = run_module(mengi_cluster.main, fake, args())
    assert result['cluster']['status'] == 'provisioning'


def test_changed_cluster_is_read_back():
    fake = api([live_cluster()], pool_scaling={'min': 1, 'max': 3})
    fake.on('GET', '/clusters/' + CLUSTER_ID, live_cluster(status='updating'))
    result = run_module(mengi_cluster.main, fake, args())
    assert result['cluster']['status'] == 'updating'


def test_wait_gives_up_after_wait_timeout():
    fake = api([live_cluster(status='provisioning')])
    fake.on('GET', '/clusters/' + CLUSTER_ID, live_cluster(status='provisioning'))
    with pytest.raises(ModuleFail) as failure:
        run_module(mengi_cluster.main, fake, args(wait=True, wait_timeout=60))
    assert 'timed out' in failure.value.args[0]['msg']
    assert 'acme-prd' in failure.value.args[0]['msg']


def test_api_refusal_is_the_failure_message():
    fake = api([])
    fake.on('POST', '/clusters', api_error('POST', '/clusters', 422, 'region pve09 is unknown'))
    with pytest.raises(ModuleFail) as failure:
        run_module(mengi_cluster.main, fake, args())
    assert 'region pve09 is unknown' in failure.value.args[0]['msg']


def test_cluster_outside_any_organization_returns_an_empty_organization_id():
    fake = api([live_cluster(organization_id=None)])
    assert run_module(mengi_cluster.main, fake, args(organization_id=None))['organization_id'] == ''
    fake = api([])
    result = run_module(mengi_cluster.main, fake, args(organization_id=None), check_mode=True)
    assert result['organization_id'] == ''
