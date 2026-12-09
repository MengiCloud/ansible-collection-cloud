# -*- coding: utf-8 -*-
# Copyright: Mengi Cloud
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type


class ModuleDocFragment(object):
    DOCUMENTATION = r'''
options:
  api_key:
    description:
      - A Mengi Cloud API key, created under Account settings, API keys.
      - Falls back to the environment variable E(MENGI_API_KEY).
    type: str
    required: true
  api_url:
    description:
      - The base URL of the Mengi Cloud API, up to and including C(/api/v1).
      - Falls back to the environment variable E(MENGI_API_URL).
    type: str
    default: https://api.mengi.cloud/api/v1
  validate_certs:
    description:
      - Whether to check the API's TLS certificate.
    type: bool
    default: true
  timeout:
    description:
      - Seconds to wait for one API request.
    type: int
    default: 60
'''

    # Modules that change something.
    ACTIONS = r'''
attributes:
  check_mode:
    description: Can run in check mode and return changed status prediction without modifying target.
    support: full
  diff_mode:
    description: Will return details on what has changed (or possibly needs changing in check_mode), when in diff mode.
    support: full
'''

    # Modules that only read.
    INFO = r'''
attributes:
  check_mode:
    description: Can run in check mode and return changed status prediction without modifying target.
    support: full
    details: The module only reads.
  diff_mode:
    description: Will return details on what has changed (or possibly needs changing in check_mode), when in diff mode.
    support: N/A
    details: The module only reads.
'''
