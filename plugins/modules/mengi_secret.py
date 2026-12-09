#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright: Mengi Cloud
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r'''
module: mengi_secret
short_description: Create a Mengi Cloud organization secret once
description:
  - Creates the organization secret when it is missing, with the given O(value) or
    a random one of the given O(format).
  - Never changes or deletes an existing secret, so a generated value stays what it
    was first generated as. Rotate a secret on the Secrets page.
  - Deployments reference it by name in an environment variable's C(secret_ref).
version_added: 0.1.0
author: Mengi Cloud (@mengi-cloud)
extends_documentation_fragment:
  - mengi.cloud.mengi
  - mengi.cloud.mengi.ACTIONS
options:
  name:
    description: The secret's name. The API stores it upper-cased, so V(netbox_key) and V(NETBOX_KEY) are one secret.
    type: str
    required: true
  organization_id:
    description:
      - The organization the secret belongs to; that organization's deployments can
        reference it. Without it, the API key owner's personal workspace.
    type: str
  value:
    description: The value the secret is created with. Never shown in output.
    type: str
  format:
    description:
      - Create the secret with a random value of this form instead of O(value).
      - V(token), 64 URL-safe characters (48 random bytes).
      - V(hex40), 40 hexadecimal characters (20 random bytes).
      - V(laravel), C(base64:) and 32 random bytes in base64, as Laravel's C(APP_KEY).
      - 'V(peppers), a JSON object C({"1": "<50 URL-safe characters>"}), as NetBox''s
        C(API_TOKEN_PEPPERS).'
    type: str
    choices: [token, hex40, laravel, peppers]
notes:
  - The diff shows only whether the secret is created, never its value.
'''

EXAMPLES = r'''
- name: Laravel's application key, generated once
  mengi.cloud.mengi_secret:
    name: LIBRENMS_APP_KEY
    organization_id: "{{ cluster.organization_id }}"
    format: laravel

- name: A given value
  mengi.cloud.mengi_secret:
    name: NETBOX_SUPERUSER_EMAIL
    organization_id: "{{ cluster.organization_id }}"
    value: admin@example.com
'''

RETURN = r'''
name:
  description: The secret's name.
  returned: always
  type: str
key:
  description: The secret's key in the secret store; empty in check mode when it would be created.
  returned: always
  type: str
'''

import base64
import json
import secrets

from ansible.module_utils.basic import AnsibleModule

from ansible_collections.mengi.cloud.plugins.module_utils.mengi import (
    MengiApiError,
    MengiClient,
    mengi_argument_spec,
)

PEPPER_LENGTH = 50


def generate(fmt):
    if fmt == 'token':
        return secrets.token_urlsafe(48)
    if fmt == 'hex40':
        return secrets.token_hex(20)
    if fmt == 'laravel':
        return 'base64:' + base64.b64encode(secrets.token_bytes(32)).decode('ascii')
    if fmt == 'peppers':
        return json.dumps({'1': secrets.token_urlsafe(48)[:PEPPER_LENGTH]})
    raise ValueError('unknown secret format {0!r}'.format(fmt))


def organization_secret(client, name, organization_id):
    """The organization-wide secret of this name: not one scoped to a
    deployment or published by a database, nor one of another organization."""
    for secret in client.list_secrets(organization_id):
        # The API stores secret names upper-cased.
        if secret['name'] != name.upper() or secret.get('deployment_id') or secret.get('database_id'):
            continue
        if organization_id and secret.get('organization_id') not in (None, organization_id):
            continue
        return secret
    return None


def run_module(module, client):
    params = module.params
    existing = organization_secret(client, params['name'], params['organization_id'])
    if existing is not None:
        return dict(changed=False, name=existing['name'], key=existing.get('key') or '',
                    diff=dict(before={}, after={}))

    name = params['name'].upper()
    shown = {'name': name, 'value': '<{0}>'.format(params['format'] or 'given value')}
    result = dict(changed=True, name=name, key='', diff=dict(before={}, after=shown))
    if module.check_mode:
        return result
    value = params['value'] if params['value'] is not None else generate(params['format'])
    body = {'name': params['name'], 'value': value}
    if params['organization_id']:
        body['organization_id'] = params['organization_id']
    created = client.post('/secrets', body, sensitive=True) or {}
    return dict(result, key=created.get('key') or '')


def main():
    module = AnsibleModule(
        argument_spec=mengi_argument_spec(
            name=dict(type='str', required=True),
            organization_id=dict(type='str'),
            value=dict(type='str', no_log=True),
            format=dict(type='str', choices=['token', 'hex40', 'laravel', 'peppers']),
        ),
        required_one_of=[('value', 'format')],
        mutually_exclusive=[('value', 'format')],
        supports_check_mode=True,
    )
    client = MengiClient(module)
    try:
        module.exit_json(**run_module(module, client))
    except MengiApiError as e:
        module.fail_json(msg=str(e))


if __name__ == '__main__':
    main()
