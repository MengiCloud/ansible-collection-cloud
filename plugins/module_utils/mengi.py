# -*- coding: utf-8 -*-
# Copyright: Mengi Cloud
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)
"""The Mengi Cloud REST client shared by every module of this collection.

Only the standard library and ansible.module_utils are used, so nothing has
to be installed on the controller besides ansible-core.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import hashlib
import json
import socket
import time

from ansible.module_utils.basic import env_fallback
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from ansible.module_utils.urls import open_url

DEFAULT_API_URL = 'https://api.mengi.cloud/api/v1'
PAGE_SIZE = 100
POLL_INTERVAL_SECONDS = 15
# Deployments without a domain of their own are served at <short id>.<this>.
APPS_DOMAIN = 'apps.mengi.cloud'


def mengi_argument_spec(**options):
    """The connection options every module takes, plus the module's own."""
    spec = dict(
        api_key=dict(type='str', required=True, no_log=True, fallback=(env_fallback, ['MENGI_API_KEY'])),
        api_url=dict(type='str', default=DEFAULT_API_URL, fallback=(env_fallback, ['MENGI_API_URL'])),
        validate_certs=dict(type='bool', default=True),
        timeout=dict(type='int', default=60),
    )
    spec.update(options)
    return spec


def filter_clusters(clusters, name=None, organization_id=None):
    """The clusters with this name and in this organization, each only when
    given. The API stores names lower-cased and stripped, and returns ids
    lower-case."""
    if name:
        clusters = [c for c in clusters if c.get('name') == name.strip().lower()]
    if organization_id:
        clusters = [c for c in clusters if (c.get('organization_id') or '').lower() == organization_id.lower()]
    return clusters


class MengiApiError(Exception):
    """A request the API refused or that did not reach it."""

    def __init__(self, method, path, status, body):
        self.method = method
        self.path = path
        self.status = status
        self.body = body
        where = 'HTTP {0}'.format(status) if status else 'request failed'
        super(MengiApiError, self).__init__('{0} on {1} {2}: {3}'.format(where, method, path, body))


class MengiWaitError(Exception):
    """A resource that failed or did not get ready in time."""


class MengiClient:
    def __init__(self, module):
        params = module.params
        self.base_url = params['api_url'].rstrip('/')
        self.validate_certs = params['validate_certs']
        self.timeout = params['timeout']
        self._headers = {
            'Authorization': 'Bearer {0}'.format(params['api_key']),
            'Accept': 'application/json',
        }

    def request(self, method, path, query=None, body=None, sensitive=False):
        """Send one request. With sensitive, an error leaves out the API's
        answer, which can echo the request body (a 422 names the input)."""
        url = self.base_url + path
        if query:
            url += '?' + urlencode(query)
        headers = dict(self._headers)
        data = None
        if body is not None:
            data = json.dumps(body)
            headers['Content-Type'] = 'application/json'
        try:
            response = open_url(
                url, method=method, data=data, headers=headers,
                validate_certs=self.validate_certs, timeout=self.timeout,
            )
            raw = response.read()
        except HTTPError as e:
            text = '(response withheld: the request holds a secret)' if sensitive else _error_text(e)
            raise MengiApiError(method, path, e.code, text)
        except URLError as e:
            raise MengiApiError(method, path, None, str(e.reason))
        except (socket.timeout, OSError) as e:
            # A timeout while reading the answer is no URLError. The request
            # may have been applied: the next run finds what it made.
            raise MengiApiError(method, path, None, 'no answer: {0}'.format(e))
        return json.loads(raw) if raw else None

    def get(self, path, query=None):
        return self.request('GET', path, query=query)

    def post(self, path, body, sensitive=False):
        return self.request('POST', path, body=body, sensitive=sensitive)

    def patch(self, path, body):
        return self.request('PATCH', path, body=body)

    def paginate(self, path, key, query=None):
        """Every item of a list endpoint that takes skip and limit."""
        items = []
        while True:
            page = self.get(path, dict(query or {}, skip=len(items), limit=PAGE_SIZE))
            items += page[key]
            if not page[key] or len(items) >= page.get('total', len(items)):
                return items

    # --- lookups shared by several modules ---------------------------------

    def list_clusters(self):
        return self.get('/clusters')['clusters']

    def find_cluster(self, name=None, cluster_id=None, organization_id=None):
        """The cluster with this id, or the one with this name, only in this
        organization when given. None when there is none; an error when the
        name is ambiguous."""
        if cluster_id:
            try:
                return self.get('/clusters/' + quote(cluster_id, safe=''))
            except MengiApiError as e:
                if e.status == 404:
                    return None
                raise
        if not name:
            return None
        matches = filter_clusters(self.list_clusters(), name, organization_id)
        if len(matches) > 1:
            raise MengiApiError('GET', '/clusters', None, 'more than one cluster is named {0!r}; '
                                'give organization_id or cluster_id'.format(name))
        return matches[0] if matches else None

    def require_cluster(self, name=None, cluster_id=None):
        cluster = self.find_cluster(name=name, cluster_id=cluster_id)
        if cluster is None:
            raise MengiApiError('GET', '/clusters', 404, 'no cluster {0!r}'.format(cluster_id or name))
        return cluster

    def list_secrets(self, organization_id=None):
        query = {'organization_id': organization_id} if organization_id else None
        return self.get('/secrets', query)['secrets']

    def wait_for_status(self, path, ok, failed, timeout, ready=None, describe=None):
        """GET path until its status is ok (and ready(resource) holds), failing
        on a status in failed or after timeout seconds."""
        deadline = time.time() + timeout
        while True:
            resource = self.get(path)
            status = resource.get('status')
            if status == ok and (ready is None or ready(resource)):
                return resource
            if status in failed:
                message = resource.get('status_message') or resource.get('error_message') or '(no message)'
                raise MengiWaitError('{0} entered {1} state: {2}'.format(describe or path, status, message))
            if time.time() > deadline:
                raise MengiWaitError('timed out after {0}s waiting for {1} to reach {2} (status={3})'.format(
                    timeout, describe or path, ok, status))
            time.sleep(POLL_INTERVAL_SECONDS)


def _error_text(error):
    try:
        return error.read().decode('utf-8', 'replace')
    except Exception:
        return error.reason


def short_id(resource_id):
    """The first block of a UUID, which the API uses in names and hosts."""
    return resource_id.split('-')[0]


def deployment_host(deployment):
    """The host a deployment is served at."""
    url = deployment.get('endpoint_url')
    if url:
        for scheme in ('https://', 'http://'):
            if url.startswith(scheme):
                url = url[len(scheme):]
        return url.rstrip('/')
    return '{0}.{1}'.format(short_id(deployment['id']), APPS_DOMAIN)


def fingerprint(value):
    """A short stand-in for a value that must not be shown, which still
    changes when the value does."""
    return hashlib.sha256(str(value).encode('utf-8')).hexdigest()[:8]
