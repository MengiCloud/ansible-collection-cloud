#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright: Mengi Cloud
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r'''
module: mengi_cluster_info
short_description: Read Mengi Cloud clusters
description:
  - Returns the clusters the API key can see, or the one with the given name or id.
version_added: 0.1.0
author: Mengi Cloud (@mengi-cloud)
extends_documentation_fragment:
  - mengi.cloud.mengi
  - mengi.cloud.mengi.INFO
options:
  name:
    description: Only the cluster with this name.
    type: str
  cluster_id:
    description: Only the cluster with this id.
    type: str
  organization_id:
    description: Only clusters of this organization.
    type: str
'''

EXAMPLES = r'''
- name: Look up a cluster by name
  mengi.cloud.mengi_cluster_info:
    name: acme-prd
  register: info

- name: Show its id
  ansible.builtin.debug:
    msg: "{{ info.clusters[0].id }}"
'''

RETURN = r'''
clusters:
  description: The matching clusters as the API returns them; empty when none match.
  returned: always
  type: list
  elements: dict
'''

from ansible.module_utils.basic import AnsibleModule

from ansible_collections.mengi.cloud.plugins.module_utils.mengi import (
    MengiApiError,
    MengiClient,
    filter_clusters,
    mengi_argument_spec,
)


def run_module(module, client):
    params = module.params
    if params['cluster_id']:
        cluster = client.find_cluster(cluster_id=params['cluster_id'])
        clusters = [cluster] if cluster else []
    else:
        clusters = client.list_clusters()
    return dict(changed=False, clusters=filter_clusters(clusters, params['name'], params['organization_id']))


def main():
    module = AnsibleModule(
        argument_spec=mengi_argument_spec(
            name=dict(type='str'),
            cluster_id=dict(type='str'),
            organization_id=dict(type='str'),
        ),
        supports_check_mode=True,
    )
    try:
        module.exit_json(**run_module(module, MengiClient(module)))
    except MengiApiError as e:
        module.fail_json(msg=str(e))


if __name__ == '__main__':
    main()
