#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright: Mengi Cloud
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r'''
module: mengi_database
short_description: Create a Mengi Cloud managed database
description:
  - Creates the managed database when its cluster has none of its name. Never
    changes or deletes one.
  - Reports, in RV(drift) and as a warning, the given settings in which an existing
    database differs, without changing them.
  - Returns the database's in-cluster host and port and the key of the secret that
    holds its password, for a deployment's environment variables to reference.
version_added: 0.1.0
author: Mengi Cloud (@mengi-cloud)
extends_documentation_fragment:
  - mengi.cloud.mengi
  - mengi.cloud.mengi.ACTIONS
options:
  name:
    description: The database's name, unique within its cluster.
    type: str
    required: true
  cluster_name:
    description: The name of the cluster the database runs on.
    type: str
  cluster_id:
    description: The id of the cluster the database runs on.
    type: str
  engine:
    description: The database engine. Required to create the database.
    type: str
    choices: [postgresql, mysql]
  engine_version:
    description: The engine's major version, for example C("17"). Required to create the database.
    type: str
  database_name:
    description: The name of the database inside the server.
    type: str
  tier:
    description: The database tier.
    type: str
    choices: [single, ha, replicated]
  storage_size_gb:
    description: The volume size.
    type: int
  memory_request_mb:
    description: The memory the server is given.
    type: int
  cpu_request:
    description: The CPU the server is given, in cores.
    type: float
  max_connections:
    description: The server's connection limit.
    type: int
  extensions:
    description: PostgreSQL extensions to enable.
    type: list
    elements: str
  external_access:
    description: Whether the database is reachable from outside its cluster.
    type: bool
  backup_enabled:
    description: Whether scheduled backups run.
    type: bool
  backup_schedule:
    description: The backup schedule, as a cron expression.
    type: str
  backup_retention_days:
    description: How long backups are kept.
    type: int
  wait:
    description:
      - Wait until the database is running and has its host, which RV(host),
        RV(port) and RV(password_secret_key) need. Skipped in check mode.
    type: bool
    default: true
  wait_timeout:
    description: Seconds to wait with O(wait).
    type: int
    default: 1200
'''

EXAMPLES = r'''
- name: A PostgreSQL database for NetBox
  mengi.cloud.mengi_database:
    name: netbox-db
    cluster_name: acme-prd
    engine: postgresql
    engine_version: "17"
    database_name: netbox
    storage_size_gb: 10
  register: netbox_db

- name: Its password as a deployment environment variable
  mengi.cloud.mengi_deployment:
    name: netbox
    cluster_name: acme-prd
    environment_variables:
      - {name: DB_HOST, value: "{{ netbox_db.host }}"}
      - {name: DB_PASSWORD, secret_ref: "{{ netbox_db.password_secret_key }}"}
'''

RETURN = r'''
database:
  description: The database as the API returns it. Only C(name) in check mode when it would be created.
  returned: always
  type: dict
id:
  description: The database's id; empty in check mode when it would be created.
  returned: always
  type: str
host:
  description: The database's host inside its cluster; empty until it runs.
  returned: always
  type: str
port:
  description: The database's port; empty until it runs.
  returned: always
  type: str
password_secret_key:
  description:
    - The key of the secret holding the database password, for C(secret_ref) in a
      deployment's environment variables. Empty until the database runs.
  returned: always
  type: str
drift:
  description: The given settings in which the existing database differs. Not changed.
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
    short_id,
)

SETTINGS = (
    'engine', 'engine_version', 'database_name', 'tier', 'storage_size_gb', 'memory_request_mb', 'cpu_request',
    'max_connections', 'extensions', 'external_access', 'backup_enabled', 'backup_schedule', 'backup_retention_days',
)
RUNNING = 'running'
FAILED = ('failed', 'error')
PASSWORD_SUFFIX = '_PASSWORD'


def settings_drift(spec, actual):
    """Given settings that differ from the live database, compared as text as
    the API returns numbers and versions in either form."""
    return ['{0}: wanted {1!r}, live {2!r}'.format(k, v, actual.get(k))
            for k, v in sorted(spec.items()) if str(actual.get(k)) != str(v)]


def password_secret_key(secrets, database_id):
    """The key of the secret in which a managed database publishes its password."""
    for secret in secrets:
        if secret.get('database_id') == short_id(database_id) and secret['name'].endswith(PASSWORD_SUFFIX):
            return secret['key']
    return ''


def run_module(module, client):
    params = module.params
    cluster = client.require_cluster(name=params['cluster_name'], cluster_id=params['cluster_id'])
    spec = dict((k, params[k]) for k in SETTINGS if params[k] is not None)
    existing = [d for d in client.paginate('/databases', 'databases', {'cluster_id': cluster['id']})
                if d.get('name') == params['name'] and d.get('cluster_id') == cluster['id']]

    drift = []
    if existing:
        database = existing[0]
        drift = settings_drift(spec, database)
        for line in drift:
            module.warn('database {0} differs, not changed: {1}'.format(params['name'], line))
        result = dict(changed=False, diff=dict(before={}, after={}))
    else:
        for required in ('engine', 'engine_version'):
            if params[required] is None:
                module.fail_json(msg='{0} is required to create database {1}'.format(required, params['name']))
        body = dict(spec, name=params['name'], cluster_id=cluster['id'])
        result = dict(changed=True, diff=dict(before={}, after=body))
        if module.check_mode:
            return dict(result, database={'name': params['name']}, id='', host='', port='',
                        password_secret_key='', drift=drift)
        database = client.post('/databases', body)

    if params['wait'] and not module.check_mode:
        database = client.wait_for_status(
            '/databases/' + quote(database['id'], safe=''), RUNNING, FAILED, params['wait_timeout'],
            ready=lambda d: bool(d.get('connection_host')), describe='database {0}'.format(params['name']))

    key = ''
    if database.get('connection_host'):
        key = password_secret_key(client.list_secrets(cluster.get('organization_id')), database['id'])
        if not key and not module.check_mode:
            module.fail_json(msg='no password secret found for database {0} ({1})'.format(params['name'], database['id']))
    return dict(result, database=database, id=database['id'], host=database.get('connection_host') or '',
                port=str(database.get('connection_port') or ''), password_secret_key=key, drift=drift)


def main():
    module = AnsibleModule(
        argument_spec=mengi_argument_spec(
            name=dict(type='str', required=True),
            cluster_name=dict(type='str'),
            cluster_id=dict(type='str'),
            engine=dict(type='str', choices=['postgresql', 'mysql']),
            engine_version=dict(type='str'),
            database_name=dict(type='str'),
            tier=dict(type='str', choices=['single', 'ha', 'replicated']),
            storage_size_gb=dict(type='int'),
            memory_request_mb=dict(type='int'),
            cpu_request=dict(type='float'),
            max_connections=dict(type='int'),
            extensions=dict(type='list', elements='str'),
            external_access=dict(type='bool'),
            backup_enabled=dict(type='bool'),
            backup_schedule=dict(type='str'),
            backup_retention_days=dict(type='int'),
            wait=dict(type='bool', default=True),
            wait_timeout=dict(type='int', default=1200),
        ),
        required_one_of=[('cluster_name', 'cluster_id')],
        mutually_exclusive=[('cluster_name', 'cluster_id')],
        supports_check_mode=True,
    )
    client = MengiClient(module)
    try:
        module.exit_json(**run_module(module, client))
    except (MengiApiError, MengiWaitError) as e:
        module.fail_json(msg=str(e))


if __name__ == '__main__':
    main()
