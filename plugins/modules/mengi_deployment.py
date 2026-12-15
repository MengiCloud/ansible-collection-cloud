#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright: Mengi Cloud
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r'''
module: mengi_deployment
short_description: Create a Mengi Cloud deployment and keep its settings in line
description:
  - Creates the deployment when its cluster has none of its name. Never deletes one.
  - On an existing deployment, changes only the given settings that can change in
    place and differ from the live ones. Environment variables are compared without
    regard to their order.
  - Fails, changing nothing, when O(cluster_name), O(deployment_type), O(app_type)
    or O(container_port) differ from the live deployment, since changing those means
    recreating it.
  - The image (O(docker_image)) and the chart (O(helm_repo_url), O(helm_chart_name))
    are used only when creating it. Image updates belong to the deployment's own
    image update settings.
  - C(${self.host}) in O(custom_values_yaml) and in environment variable values is
    replaced by the deployment's own host (RV(host)). A new deployment gets it in a
    second request once it has an id.
version_added: 0.1.0
author: Mengi Cloud (@mengi-cloud)
extends_documentation_fragment:
  - mengi.cloud.mengi
  - mengi.cloud.mengi.ACTIONS
options:
  name:
    description: The deployment's name, unique within its cluster.
    type: str
    required: true
  cluster_name:
    description: The name of the cluster the deployment runs on.
    type: str
  cluster_id:
    description: The id of the cluster the deployment runs on.
    type: str
  deployment_type:
    description: How the app is deployed, for example V(docker) or V(helm).
    type: str
  app_type:
    description: The kind of app.
    type: str
    choices: [web_app, api, database, static_site, container, helm]
  container_port:
    description: The port the container listens on.
    type: int
  docker_image:
    description: The image of a V(docker) deployment. Used only when creating it.
    type: str
  helm_repo_url:
    description: The chart repository of a V(helm) deployment. Used only when creating it.
    type: str
  helm_chart_name:
    description: The chart of a V(helm) deployment. Used only when creating it.
    type: str
  helm_chart_version:
    description: The chart version.
    type: str
  custom_values_yaml:
    description:
      - Helm values for the chart, as YAML text, for example
        C("{{ lookup('ansible.builtin.template', 'values/netbox.yaml.j2') }}").
    type: str
  environment_variables:
    description:
      - The container's environment, or for a chart the keys of its C(<name>-secrets)
        Secret. Each has a plain O(environment_variables[].value) or a
        O(environment_variables[].secret_ref).
      - Replaces the whole list when it differs.
    type: list
    elements: dict
    suboptions:
      name:
        description: The variable's name.
        type: str
        required: true
      value:
        description:
          - A plain value, not secret. The diff shows it only as a fingerprint, but it is in the task's
            arguments and in the returned RV(deployment). Use O(environment_variables[].secret_ref) for secrets.
        type: str
      secret_ref:
        description:
          - The secret holding the value, by name for an organization secret (see
            M(mengi.cloud.mengi_secret)) or by key for a database password (see
            RV(mengi.cloud.mengi_database#module:password_secret_key)).
        type: str
  cpu_request:
    description: CPU cores per replica.
    type: float
  memory_request_mb:
    description: Memory per replica.
    type: int
  replicas:
    description: The number of replicas.
    type: int
  command:
    description: Overrides the image's entrypoint.
    type: list
    elements: str
  args:
    description: Overrides the image's command.
    type: list
    elements: str
  volumes:
    description: Persistent volumes, each with C(path), C(sizeGb) and an optional C(purpose).
    type: list
    elements: dict
  run_as_uid:
    description: The user id the container runs as.
    type: int
  health_checks:
    description: The C(startup), C(liveness) and C(readiness) probes.
    type: dict
  additional_ports:
    description: Ports besides O(container_port), each with C(port) and optional C(name) and C(protocol).
    type: list
    elements: dict
  failover_health_route:
    description: Whether the deployment serves the DNS failover health route.
    type: bool
  image_update_strategy:
    description: How new images are rolled out, for example V(semver) or V(digest).
    type: str
  image_update_constraint:
    description: The tag or version range new images must match.
    type: str
  image_allow_tags:
    description: A regular expression of tags to consider.
    type: str
  image_ignore_tags:
    description: A regular expression of tags to skip.
    type: str
  custom_domain:
    description: A domain of the customer's own that the deployment is served at.
    type: str
  custom_domain_target:
    description:
      - The IP address the custom domain's DNS record points at, when that is not the
        cluster's ingress address, such as a public address a firewall forwards to a
        private-ingress cluster. Needs O(custom_domain).
    type: str
  storage_size_gb:
    description: Used only when creating the deployment.
    type: int
  https_redirect:
    description: Used only when creating the deployment.
    type: bool
  backups:
    description: Scheduled backups. Used only when creating the deployment.
    type: dict
  wait:
    description: Wait until the deployment is running. Skipped in check mode.
    type: bool
    default: false
  wait_timeout:
    description: Seconds to wait with O(wait).
    type: int
    default: 1800
'''

EXAMPLES = r'''
- name: Odoo, with its database password from the managed database
  mengi.cloud.mengi_deployment:
    name: odoo
    cluster_name: acme-prd
    deployment_type: docker
    docker_image: odoo:19.0
    image_update_strategy: digest
    image_update_constraint: "19.0"
    container_port: 8069
    cpu_request: 0.5
    memory_request_mb: 1024
    environment_variables:
      - {name: PGHOST, value: "{{ odoo_db.host }}"}
      - {name: PGPASSWORD, secret_ref: "{{ odoo_db.password_secret_key }}"}
    wait: true

- name: NetBox from its chart, with values that name its own host
  mengi.cloud.mengi_deployment:
    name: netbox
    cluster_name: acme-prd
    deployment_type: helm
    helm_repo_url: https://charts.netbox.oss.netboxlabs.com/
    helm_chart_name: netbox
    helm_chart_version: 8.4.4
    # The template may use ${self.host}, filled in by the module.
    custom_values_yaml: "{{ lookup('ansible.builtin.template', 'values/netbox.yaml.j2') }}"
    environment_variables:
      - {name: secret_key, secret_ref: NETBOX_SECRET_KEY}
'''

RETURN = r'''
deployment:
  description: The deployment as the API returns it. Only C(name) in check mode when it would be created.
  returned: always
  type: dict
id:
  description: The deployment's id; empty in check mode when it would be created.
  returned: always
  type: str
host:
  description:
    - The host the deployment is served at, C(<first block of its id>.apps.mengi.cloud)
      or the host of its endpoint URL. Empty in check mode when it would be created.
  returned: always
  type: str
changes:
  description: The settings that were (or in check mode would be) changed.
  returned: always
  type: list
  elements: str
'''

import re

from ansible.module_utils.basic import AnsibleModule
from urllib.parse import quote

from ansible_collections.mengi.cloud.plugins.module_utils.mengi import (
    MengiApiError,
    MengiClient,
    MengiWaitError,
    deployment_host,
    fingerprint,
    mengi_argument_spec,
)

# Changing these means recreating the deployment: refuse instead.
IMMUTABLE_FIELDS = ('cluster_id', 'deployment_type', 'app_type', 'container_port')
PATCHABLE_FIELDS = (
    'cpu_request', 'memory_request_mb', 'replicas', 'image_update_strategy', 'image_update_constraint',
    'image_allow_tags', 'image_ignore_tags', 'custom_domain', 'custom_domain_target', 'custom_values_yaml',
    'helm_chart_version',
    'environment_variables', 'failover_health_route', 'additional_ports', 'command', 'args', 'volumes',
    'run_as_uid', 'health_checks',
)
# The create request does not take these; they follow in a patch.
PATCH_ONLY_FIELDS = (
    'image_update_strategy', 'image_update_constraint', 'image_allow_tags', 'image_ignore_tags', 'custom_domain',
    'custom_domain_target',
)
CREATE_ONLY_FIELDS = (
    'deployment_type', 'app_type', 'container_port', 'docker_image', 'helm_repo_url', 'helm_chart_name',
    'storage_size_gb', 'https_redirect', 'backups',
)
# Multi-line texts, which the diff shows line by line rather than as one JSON string.
TEXT_FIELDS = ('custom_values_yaml', 'args')
SELF_HOST = re.compile(r'\$\{self\.host\}')
# What a new deployment's values get until it has an id and so a host.
PENDING_HOST = 'pending.invalid'
RUNNING = 'running'
FAILED = ('failed', 'error')


def render(spec, host):
    """The spec with ${self.host} filled in."""
    spec = dict(spec)
    if spec.get('custom_values_yaml') is not None:
        spec['custom_values_yaml'] = SELF_HOST.sub(host, spec['custom_values_yaml'])
    if spec.get('environment_variables') is not None:
        spec['environment_variables'] = [
            dict(var, value=SELF_HOST.sub(host, var['value'])) if var.get('value') is not None else var
            for var in spec['environment_variables']
        ]
    return spec


def clean_env(variables):
    """Environment entries as the API takes them: only the keys that are set."""
    return [dict((k, v) for k, v in var.items() if v is not None) for var in variables]


def live_field(actual, field):
    value = actual.get(field)
    if value is not None:
        return value
    return (actual.get('config') or {}).get(field)


def env_key(variables):
    return sorted(((v.get('name') or ''), v.get('value'), v.get('secret_ref')) for v in (variables or []))


def env_shown(variables):
    """Environment entries without their plain values: the secret they name,
    or a fingerprint of the value."""
    return dict(
        (v['name'], 'secret:' + v['secret_ref'] if v.get('secret_ref') else 'value:' + fingerprint(v.get('value')))
        for v in (variables or [])
    )


def without_none(item):
    return dict((k, v) for k, v in item.items() if v is not None)


def as_stored(field, value):
    """The value as the API stores it: an empty list, object or text clears
    the setting, a custom domain is stripped, unset keys are dropped and
    defaults filled in."""
    if field in ('custom_domain', 'custom_domain_target'):
        value = value.strip()
    elif field == 'additional_ports':
        value = [without_none(port) for port in value]
    elif field == 'health_checks':
        value = dict((kind, dict({'enabled': True}, **without_none(probe)))
                     for kind, probe in value.items() if probe is not None)
    elif field == 'volumes':
        return [dict({'sizeGb': 10, 'purpose': None}, **volume) for volume in value]
    if field in ('custom_domain', 'custom_domain_target', 'additional_ports', 'health_checks', 'command', 'args'):
        return value or None
    return value


def volumes_differ(desired, live):
    """The API raises a volume's size to the provider's smallest, so a live
    volume at least as large as asked for matches."""
    live = live or []
    if len(desired) != len(live):
        return True
    return any(want['path'] != have.get('path') or want['purpose'] != have.get('purpose')
               or int(want['sizeGb']) > int(have.get('sizeGb') or 0)
               for want, have in zip(desired, live))


def differs(field, desired, actual):
    live = live_field(actual, field)
    if field == 'environment_variables':
        return env_key(desired) != env_key(live)
    if field == 'volumes':
        return volumes_differ(as_stored(field, desired), live)
    return as_stored(field, desired) != live


def shown(field, value):
    return env_shown(value) if field == 'environment_variables' else value


def as_text(value):
    if value is None:
        return ''
    if isinstance(value, list):
        return '\n'.join(value) + '\n'
    return value if value.endswith('\n') else value + '\n'


def build_diff(name, before, after):
    """Ansible diffs: one of the settings, then one per multi-line text, so
    that a changed values file reads as a unified diff."""
    diffs = [dict(
        before=dict((k, v) for k, v in before.items() if k not in TEXT_FIELDS),
        after=dict((k, v) for k, v in after.items() if k not in TEXT_FIELDS),
    )]
    for field in TEXT_FIELDS:
        if field in before or field in after:
            diffs.append(dict(before_header='{0} {1}'.format(name, field), after_header='{0} {1}'.format(name, field),
                              before=as_text(before.get(field)), after=as_text(after.get(field))))
    return diffs


def immutable_drift(spec, actual):
    return ['{0}: wanted {1!r}, live {2!r}'.format(f, spec[f], actual.get(f))
            for f in IMMUTABLE_FIELDS if spec.get(f) is not None and str(spec[f]) != str(actual.get(f))]


def update_existing(module, client, spec, actual):
    drift = immutable_drift(spec, actual)
    if drift:
        module.fail_json(msg='deployment {0} differs in settings that cannot change without recreating it: {1}'.format(
            actual['name'], '; '.join(drift)), drift=drift)
    spec = render(spec, deployment_host(actual))
    patch = dict((f, spec[f]) for f in PATCHABLE_FIELDS if spec.get(f) is not None and differs(f, spec[f], actual))
    before = dict((f, shown(f, live_field(actual, f))) for f in patch)
    after = dict((f, shown(f, v)) for f, v in patch.items())
    if patch and not module.check_mode:
        client.patch('/deployments/' + quote(actual['id'], safe=''), patch)
    return dict(changed=bool(patch), changes=sorted(patch), diff=build_diff(actual['name'], before, after))


def create(module, client, spec):
    pending = render(spec, PENDING_HOST)
    body = dict((k, v) for k, v in pending.items() if k not in PATCH_ONLY_FIELDS)
    follow_up = dict((k, pending[k]) for k in PATCH_ONLY_FIELDS if k in pending)
    result = dict(changed=True, changes=['create deployment {0}'.format(spec['name'])],
                  diff=build_diff(spec['name'], {}, dict((k, shown(k, v)) for k, v in pending.items())))
    if module.check_mode:
        return result, None
    created = client.post('/deployments', body)
    # The values can name the deployment's own host only once it has an id.
    own = render(spec, deployment_host(created))
    for field in ('custom_values_yaml', 'environment_variables'):
        if own.get(field) != pending.get(field):
            follow_up[field] = own[field]
    if follow_up:
        client.patch('/deployments/' + quote(created['id'], safe=''), follow_up)
    return result, created


def run_module(module, client):
    params = module.params
    cluster = client.require_cluster(name=params['cluster_name'], cluster_id=params['cluster_id'])
    fields = PATCHABLE_FIELDS + CREATE_ONLY_FIELDS
    spec = dict((k, params[k]) for k in fields if params.get(k) is not None)
    if 'environment_variables' in spec:
        spec['environment_variables'] = clean_env(spec['environment_variables'])
    spec.update(name=params['name'], cluster_id=cluster['id'])

    existing = [d for d in client.paginate('/deployments', 'deployments', {'cluster_id': cluster['id']})
                if d.get('name') == params['name'] and d.get('cluster_id') == cluster['id']]
    if existing:
        actual = existing[0]
        result = update_existing(module, client, spec, actual)
    else:
        result, actual = create(module, client, spec)
        if actual is None:
            return dict(result, deployment={'name': params['name']}, id='', host='')

    path = '/deployments/' + quote(actual['id'], safe='')
    if params['wait'] and not module.check_mode:
        actual = client.wait_for_status(path, RUNNING, FAILED, params['wait_timeout'],
                                        describe='deployment {0}'.format(params['name']))
    elif result['changed'] and not module.check_mode:
        actual = client.get(path)
    return dict(result, deployment=actual, id=actual['id'], host=deployment_host(actual))


def main():
    module = AnsibleModule(
        argument_spec=mengi_argument_spec(
            name=dict(type='str', required=True),
            cluster_name=dict(type='str'),
            cluster_id=dict(type='str'),
            deployment_type=dict(type='str'),
            app_type=dict(type='str', choices=['web_app', 'api', 'database', 'static_site', 'container', 'helm']),
            container_port=dict(type='int'),
            docker_image=dict(type='str'),
            helm_repo_url=dict(type='str'),
            helm_chart_name=dict(type='str'),
            helm_chart_version=dict(type='str'),
            custom_values_yaml=dict(type='str'),
            environment_variables=dict(type='list', elements='dict', options=dict(
                name=dict(type='str', required=True),
                value=dict(type='str'),
                secret_ref=dict(type='str', no_log=False),
            ), mutually_exclusive=[('value', 'secret_ref')]),
            cpu_request=dict(type='float'),
            memory_request_mb=dict(type='int'),
            replicas=dict(type='int'),
            command=dict(type='list', elements='str'),
            args=dict(type='list', elements='str'),
            volumes=dict(type='list', elements='dict'),
            run_as_uid=dict(type='int'),
            health_checks=dict(type='dict'),
            additional_ports=dict(type='list', elements='dict'),
            failover_health_route=dict(type='bool'),
            image_update_strategy=dict(type='str'),
            image_update_constraint=dict(type='str'),
            image_allow_tags=dict(type='str'),
            image_ignore_tags=dict(type='str'),
            custom_domain=dict(type='str'),
            custom_domain_target=dict(type='str'),
            storage_size_gb=dict(type='int'),
            https_redirect=dict(type='bool'),
            backups=dict(type='dict'),
            wait=dict(type='bool', default=False),
            wait_timeout=dict(type='int', default=1800),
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
