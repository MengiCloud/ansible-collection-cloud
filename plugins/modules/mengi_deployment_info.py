#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright: Mengi Cloud
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r'''
module: mengi_deployment_info
short_description: Read Mengi Cloud deployments
description:
  - Returns the deployments on a cluster, or the one with the given name, each with
    the host it is served at.
version_added: 0.1.0
author: Mengi Cloud (@mengi-cloud)
extends_documentation_fragment:
  - mengi.cloud.mengi
  - mengi.cloud.mengi.INFO
options:
  cluster_name:
    description: The name of the cluster.
    type: str
  cluster_id:
    description: The id of the cluster.
    type: str
  name:
    description: Only the deployment with this name.
    type: str
'''

EXAMPLES = r'''
- name: The host LibreNMS is served at
  mengi.cloud.mengi_deployment_info:
    cluster_name: acme-prd
    name: librenms
  register: info

- name: Show it
  ansible.builtin.debug:
    msg: "https://{{ info.deployments[0].host }}"
'''

RETURN = r'''
deployments:
  description:
    - The matching deployments as the API returns them, each with an added C(host),
      the host it is served at. Empty when none match.
  returned: always
  type: list
  elements: dict
'''

from ansible.module_utils.basic import AnsibleModule

from ansible_collections.mengi.cloud.plugins.module_utils.mengi import (
    MengiApiError,
    MengiClient,
    deployment_host,
    mengi_argument_spec,
)


def run_module(module, client):
    params = module.params
    cluster = client.require_cluster(name=params['cluster_name'], cluster_id=params['cluster_id'])
    deployments = [
        dict(d, host=deployment_host(d))
        for d in client.paginate('/deployments', 'deployments', {'cluster_id': cluster['id']})
        if d.get('cluster_id') == cluster['id'] and (not params['name'] or d.get('name') == params['name'])
    ]
    return dict(changed=False, deployments=deployments)


def main():
    module = AnsibleModule(
        argument_spec=mengi_argument_spec(
            cluster_name=dict(type='str'),
            cluster_id=dict(type='str'),
            name=dict(type='str'),
        ),
        required_one_of=[('cluster_name', 'cluster_id')],
        mutually_exclusive=[('cluster_name', 'cluster_id')],
        supports_check_mode=True,
    )
    try:
        module.exit_json(**run_module(module, MengiClient(module)))
    except MengiApiError as e:
        module.fail_json(msg=str(e))


if __name__ == '__main__':
    main()
