#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright: Mengi Cloud
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r'''
module: mengi_cluster
short_description: Create a Mengi Cloud cluster and keep its scaling in line
description:
  - Creates the cluster when no cluster has its name. Never deletes one.
  - On an existing cluster, reconciles what can change in place, namely the worker
    pool's scaling, a fixed worker count, the worker hosts, O(server_type) and
    O(component_bundle_version). All other settings are only used to create the
    cluster.
  - Fails, changing nothing, when O(provider), O(region), O(tier), O(use_byoc) or
    the cloud credential differ from the live cluster, since changing those means
    recreating it.
version_added: 0.1.0
author: Mengi Cloud (@mengi-cloud)
extends_documentation_fragment:
  - mengi.cloud.mengi
  - mengi.cloud.mengi.ACTIONS
options:
  name:
    description: The cluster's name, by which it is found.
    type: str
    required: true
  organization_id:
    description:
      - The organization the cluster is created in. Without it a new cluster lands
        in the personal workspace of the API key's owner.
      - Also tells clusters of the same name in different organizations apart.
    type: str
  provider:
    description: The cloud provider, for example C(hetzner) or C(proxmox).
    type: str
  region:
    description: The provider's region; for Proxmox VE, the host of the control plane.
    type: str
  geographic_region:
    description: Used only when creating the cluster.
    type: str
  tier:
    description: The cluster tier.
    type: str
    choices: [shared, dedicated, production]
  use_byoc:
    description: Whether the cluster runs on the customer's own cloud account.
    type: bool
  cloud_credential_name:
    description:
      - The name of the cloud credential (Bring Your Own Cloud) the cluster uses.
      - Resolved to its id; mutually exclusive with O(cloud_credential_id).
    type: str
  cloud_credential_id:
    description: The id of the cloud credential the cluster uses.
    type: str
  kubernetes_version:
    description: Used only when creating the cluster.
    type: str
  server_type:
    description:
      - The worker nodes' machine type. A change replaces the nodes one at a time.
    type: str
  component_bundle_version:
    description:
      - The release channel of the platform components. A new cluster starts on V(stable); a change to
        V(latest) is made once the cluster runs.
    type: str
    choices: [stable, latest]
  autoscaling_enabled:
    description: Whether the node autoscaler runs, reconciled together with O(min_nodes) and O(max_nodes).
    type: bool
  min_nodes:
    description: The autoscaler's lower bound.
    type: int
  max_nodes:
    description: The autoscaler's upper bound.
    type: int
  proxmox:
    description:
      - The Proxmox VE settings, as the API's C(proxmox) object (pool, image_storage,
        vm_ids, network, control_plane, workers, volume_storage).
      - Of these, only C(workers.scaling), C(workers.count) (without C(scaling)) and
        C(workers.hosts) are reconciled; the rest is used only when creating.
      - With C(workers.scaling) (C(min), C(max)) the first worker pool autoscales
        between them and C(workers.count) is only the count it is created with.
        Without C(scaling), C(workers.count) is kept as a fixed worker count.
    type: dict
  wait:
    description: Wait until the cluster is running.
    type: bool
    default: false
  wait_timeout:
    description: Seconds to wait with O(wait).
    type: int
    default: 2700
'''

EXAMPLES = r'''
- name: A Dedicated cluster on Hetzner
  mengi.cloud.mengi_cluster:
    name: shop-prd
    organization_id: 5d1f3c2a-7b4e-4c19-9a6e-2f8d0c4b7e91
    provider: hetzner
    region: fsn1
    tier: dedicated
    wait: true
  register: cluster

- name: A cluster on the customer's own Proxmox VE whose workers autoscale
  mengi.cloud.mengi_cluster:
    name: acme-prd
    provider: proxmox
    region: pve01
    tier: dedicated
    use_byoc: true
    cloud_credential_name: Acme Proxmox VE pve01
    proxmox:
      pool: mengi
      image_storage: mengi-seed
      vm_ids: {first: 9000, last: 9019}
      # network, control_plane, volume_storage ...
      workers:
        count: 1
        scaling: {min: 1, max: 6}
        hosts: []
        cores: 4
        memory_mib: 8192
        disk_gib: 60
        storage: local-zfs
'''

RETURN = r'''
cluster:
  description: The cluster as the API returns it. Only C(name) in check mode when it would be created.
  returned: always
  type: dict
id:
  description: The cluster's id; empty in check mode when it would be created.
  returned: always
  type: str
organization_id:
  description: The organization the cluster belongs to.
  returned: always
  type: str
changes:
  description: What was (or in check mode would be) changed, one line each.
  returned: always
  type: list
  elements: str
'''

from ansible.module_utils.basic import AnsibleModule
from urllib.parse import quote

from ansible_collections.mengi.cloud.plugins.module_utils.mengi import (
    MengiApiError,
    MengiClient,
    MengiWaitError,
    mengi_argument_spec,
)

# Changing these means recreating the cluster: refuse instead.
IMMUTABLE_FIELDS = ('provider', 'region', 'tier', 'use_byoc', 'cloud_credential_id')
# Fields the cluster response names differently from the create request.
RESPONSE_FIELDS = {'use_byoc': 'is_byoc'}
CREATE_FIELDS = (
    'name', 'organization_id', 'provider', 'region', 'geographic_region', 'tier', 'use_byoc',
    'cloud_credential_id', 'kubernetes_version', 'server_type', 'component_bundle_version',
    'autoscaling_enabled', 'min_nodes', 'max_nodes', 'proxmox',
)
AUTOSCALING_FIELDS = ('autoscaling_enabled', 'min_nodes', 'max_nodes')
# The worker pool every Proxmox VE cluster is created with.
FIRST_POOL = 'workers'
RUNNING = 'running'
FAILED = ('error',)


def create_request(spec):
    """The cluster as the create endpoint takes it: without workers.scaling,
    which the next run sets on the pool."""
    workers = (spec.get('proxmox') or {}).get('workers') or {}
    if 'scaling' not in workers:
        return spec
    workers = dict((k, v) for k, v in workers.items() if k != 'scaling')
    return dict(spec, proxmox=dict(spec['proxmox'], workers=workers))


def immutable_drift(spec, actual):
    drift = []
    for field in IMMUTABLE_FIELDS:
        if spec.get(field) is None:
            continue
        live = actual.get(RESPONSE_FIELDS.get(field, field))
        if spec[field] != live:
            drift.append('{0}: wanted {1!r}, live {2!r}'.format(field, spec[field], live))
    return drift


class ClusterReconciler:
    def __init__(self, module, client, spec, actual):
        self.module = module
        self.client = client
        self.spec = spec
        self.actual = actual
        self.path = '/clusters/' + quote(actual['id'], safe='')
        self.changes = []
        self.before = {}
        self.after = {}

    def change(self, key, current, desired, method, path, body, note=''):
        self.changes.append('{0}: {1!r} -> {2!r}{3}'.format(key, current, desired, note))
        self.before[key] = current
        self.after[key] = desired
        if not self.module.check_mode:
            self.client.request(method, path, body=body)

    def run(self):
        self.reconcile_workers()
        self.reconcile_autoscaling()
        for key, endpoint, body_key in (
            ('server_type', '/server-type', 'server_type'),
            ('component_bundle_version', '/component-bundle', 'version'),
        ):
            desired = self.spec.get(key)
            if desired is not None and desired != self.actual.get(key):
                self.change(key, self.actual.get(key), desired, 'PATCH', self.path + endpoint, {body_key: desired})

    def reconcile_workers(self):
        """The first worker pool, read from the pool itself: the cluster's
        stored settings name it under worker_pools, not workers."""
        workers = (self.spec.get('proxmox') or {}).get('workers')
        if not workers:
            return
        pool_path = self.path + '/worker-pools/' + FIRST_POOL
        pool = self.client.get(pool_path)
        if workers.get('scaling') is not None:
            # The pool autoscales within its bounds: reconcile the bounds,
            # never the count, which is the autoscaler's to set.
            desired = {'min': workers['scaling']['min'], 'max': workers['scaling']['max']}
            current = pool.get('scaling')
            if desired != current:
                self.change('workers.scaling', current, desired, 'PATCH', pool_path, {'scaling': desired})
        elif workers.get('count') is not None:
            # A fixed count goes through the autoscaling endpoint as equal bounds.
            desired = workers['count']
            current = pool.get('size')
            if desired != current:
                body = {'autoscaling_enabled': False, 'min_nodes': desired, 'max_nodes': desired}
                self.change('workers.count', current, desired, 'PATCH', self.path + '/autoscaling', body)

        desired_hosts = workers.get('hosts')
        if desired_hosts is not None:
            # The API stores Proxmox VE node names lower-cased.
            desired_hosts = [host.lower() for host in desired_hosts]
        current_hosts = pool.get('hosts')
        if desired_hosts is not None and desired_hosts != current_hosts:
            self.change('workers.hosts', current_hosts, desired_hosts, 'PATCH', self.path + '/worker-hosts',
                        {'hosts': desired_hosts}, note=' (workers move one at a time)')

    def reconcile_autoscaling(self):
        if all(self.spec.get(k) is None for k in AUTOSCALING_FIELDS):
            return
        current = dict((k, self.actual.get(k)) for k in AUTOSCALING_FIELDS)
        desired = dict((k, current[k] if self.spec.get(k) is None else self.spec[k]) for k in AUTOSCALING_FIELDS)
        if desired != current:
            self.change('autoscaling', current, desired, 'PATCH', self.path + '/autoscaling', desired)


def resolve_credential(client, spec):
    name = spec.pop('cloud_credential_name', None)
    if name is None:
        return spec
    credentials = client.get('/cloud-credentials')['credentials']
    ids = [c['id'] for c in credentials if c.get('name') == name]
    if len(ids) != 1:
        known = sorted(c.get('name') for c in credentials)
        raise MengiApiError('GET', '/cloud-credentials', None, '{0} cloud credentials are named {1!r}; known: {2}'.format(
            len(ids), name, known))
    spec['cloud_credential_id'] = ids[0]
    return spec


def run_module(module, client):
    params = module.params
    spec = dict((k, params[k]) for k in CREATE_FIELDS + ('cloud_credential_name',) if params.get(k) is not None)
    if spec.get('region'):
        # The API stores regions lower-cased.
        spec['region'] = spec['region'].lower()
    workers = (spec.get('proxmox') or {}).get('workers') or {}
    if workers.get('count') is not None and workers.get('scaling') is None and any(
            spec.get(k) is not None for k in AUTOSCALING_FIELDS):
        module.fail_json(msg='proxmox.workers.count without proxmox.workers.scaling is a fixed worker count, '
                             'set through the same endpoint as {0}: give one or the other'.format(
                                 ', '.join(AUTOSCALING_FIELDS)))
    spec = resolve_credential(client, spec)
    actual = client.find_cluster(name=params['name'], organization_id=params['organization_id'])

    if actual is None:
        body = create_request(spec)
        result = dict(changed=True, changes=['create cluster {0}'.format(params['name'])],
                      diff=dict(before={}, after=body))
        if module.check_mode:
            return dict(result, cluster={'name': params['name']}, id='', organization_id=params['organization_id'] or '')
        actual = client.post('/clusters', body)
    else:
        drift = immutable_drift(spec, actual)
        if drift:
            module.fail_json(msg='cluster {0} differs in settings that cannot change without recreating it: {1}'.format(
                params['name'], '; '.join(drift)), drift=drift)
        reconciler = ClusterReconciler(module, client, spec, actual)
        reconciler.run()
        result = dict(changed=bool(reconciler.changes), changes=reconciler.changes,
                      diff=dict(before=reconciler.before, after=reconciler.after))

    path = '/clusters/' + quote(actual['id'], safe='')
    if params['wait'] and not module.check_mode:
        actual = client.wait_for_status(path, RUNNING, FAILED, params['wait_timeout'],
                                        describe='cluster {0}'.format(params['name']))
    elif result['changed'] and not module.check_mode:
        actual = client.get(path)
    return dict(result, cluster=actual, id=actual['id'], organization_id=actual.get('organization_id') or '')


def main():
    module = AnsibleModule(
        argument_spec=mengi_argument_spec(
            name=dict(type='str', required=True),
            organization_id=dict(type='str'),
            provider=dict(type='str'),
            region=dict(type='str'),
            geographic_region=dict(type='str'),
            tier=dict(type='str', choices=['shared', 'dedicated', 'production']),
            use_byoc=dict(type='bool'),
            cloud_credential_name=dict(type='str'),
            cloud_credential_id=dict(type='str'),
            kubernetes_version=dict(type='str'),
            server_type=dict(type='str'),
            component_bundle_version=dict(type='str', choices=['stable', 'latest']),
            autoscaling_enabled=dict(type='bool'),
            min_nodes=dict(type='int'),
            max_nodes=dict(type='int'),
            proxmox=dict(type='dict'),
            wait=dict(type='bool', default=False),
            wait_timeout=dict(type='int', default=2700),
        ),
        mutually_exclusive=[('cloud_credential_name', 'cloud_credential_id')],
        supports_check_mode=True,
    )
    client = MengiClient(module)
    try:
        module.exit_json(**run_module(module, client))
    except (MengiApiError, MengiWaitError) as e:
        module.fail_json(msg=str(e))


if __name__ == '__main__':
    main()
